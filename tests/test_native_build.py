"""Check that native code builds against the bundled FFmpeg and libheif.

A small C program is compiled with the headers in get_include_dir() and linked
against the libraries in get_library_dir(), once with the flags written by hand
and once with the flags pkg-config reads from get_pkgconfig_dir(). Running it
checks that it loads the bundled libraries, which match the headers.

It uses cc (or $CC) on Linux and macOS and MSVC's cl on Windows, and pkgconf or
pkg-config. The tests are skipped when these are not found, except on CI.
"""

import importlib.metadata
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import Any

import pytest

import torchcodec_ffmpeg

# The libraries the program links against, in link order
LIBRARIES = ["avformat", "avcodec", "avutil", "heif"]

PROGRAM = r"""
#include <stdio.h>

#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/avutil.h>
#include <libavutil/ffversion.h>
#include <libheif/heif.h>

int main(void) {
    printf(
        "{\"version_info\": \"%s\", \"header_version\": \"%s\", "
        "\"avcodec\": [%u, %u], \"avformat\": [%u, %u], "
        "\"heif\": [\"%s\", \"%s\"], \"h264_decoder\": %d}\n",
        av_version_info(), FFMPEG_VERSION,
        avcodec_version(), (unsigned)LIBAVCODEC_VERSION_INT,
        avformat_version(), (unsigned)LIBAVFORMAT_VERSION_INT,
        heif_get_version(), LIBHEIF_VERSION,
        avcodec_find_decoder(AV_CODEC_ID_H264) != NULL);
    return 0;
}
"""


def find_tool(*names: str) -> str:
    """Find a build tool, or skip the test when it is missing outside of CI.

    The scripts directory of the running Python is also searched, as tools
    installed with pip (such as the pkgconf package) are put there.

    Args:
        *names (str): The names of the tool to look for, in order.

    Returns:
        str: The path of the first tool found.
    """
    path = os.pathsep.join([sysconfig.get_path("scripts"), os.environ["PATH"]])
    for name in names:
        found = shutil.which(name, path=path)
        if found is not None:
            return found
    # CI provides every tool, so a missing one is a broken setup, not a skip
    if os.environ.get("CI"):
        pytest.fail(f"None of {names} found")
    pytest.skip(f"None of {names} found")


def split_windows_command_line(command_line: str) -> list[str]:
    """Split a command line into arguments by the rules of the MSVC C runtime.

    pkgconf --msvc-syntax writes a path with spaces in double quotes, as in
    /I"C:\\Program Files\\include", which cl takes as one argument without the
    quotes. Unlike POSIX shells, backslashes escape only double quotes: 2n
    backslashes before a double quote become n backslashes and the quote opens
    or closes a quoted part, 2n+1 become n backslashes and a literal quote, and
    other backslashes are kept as they are.

    Args:
        command_line (str): The command line to split, such as pkgconf's output.

    Returns:
        list[str]: The arguments, without the quotes that group them.
    """
    arguments: list[str] = []
    argument = ""
    in_argument = False
    quoted = False
    backslashes = 0
    for char in command_line:
        if char == "\\":
            backslashes += 1
            in_argument = True
            continue
        # Backslashes before a double quote escape it or each other
        if char == '"':
            argument += "\\" * (backslashes // 2)
            if backslashes % 2 == 1:
                argument += '"'
            else:
                quoted = not quoted
            backslashes = 0
            in_argument = True
            continue
        argument += "\\" * backslashes
        backslashes = 0
        # Whitespace outside double quotes ends the argument
        if char in " \t\r\n" and quoted is False:
            if in_argument is True:
                arguments.append(argument)
                argument = ""
                in_argument = False
            continue
        argument += char
        in_argument = True
    argument += "\\" * backslashes
    if in_argument is True:
        arguments.append(argument)
    return arguments


def build_and_run(tmp_path: Path, cflags: list[str], libs: list[str]) -> dict[str, Any]:
    """Compile the program with the given flags, run it and parse its output.

    Args:
        tmp_path (Path): The directory to build in.
        cflags (list[str]): The compiler flags, in the syntax of the compiler.
        libs (list[str]): The linker flags, in the syntax of the compiler.

    Returns:
        dict[str, Any]: The versions and results the program printed.
    """
    source = tmp_path / "program.c"
    source.write_text(PROGRAM)
    library_dir = torchcodec_ffmpeg.get_library_dir()
    env = dict(os.environ)
    if sys.platform == "win32":
        executable = tmp_path / "program.exe"
        command = [
            find_tool("cl"),
            "/nologo",
            str(source),
            f"/Fe{executable}",
            *cflags,
            "/link",
            *libs,
        ]
        # The program finds the DLLs on PATH, as an extension module finds
        # them through the DLL directory install() adds
        env["PATH"] = os.pathsep.join([library_dir, env["PATH"]])
    else:
        executable = tmp_path / "program"
        # The rpath lets the program find the libraries, as install() does for
        # an extension module by loading them first
        command = [
            find_tool(os.environ.get("CC", "cc")),
            str(source),
            "-o",
            str(executable),
            *cflags,
            *libs,
            f"-Wl,-rpath,{library_dir}",
        ]
    subprocess.run(command, check=True, cwd=tmp_path)
    output = subprocess.run(
        [str(executable)], check=True, capture_output=True, text=True, env=env
    ).stdout
    return json.loads(output)


def check_result(result: dict[str, Any]) -> None:
    """Check that the program ran with the bundled libraries matching the headers.

    Args:
        result (dict[str, Any]): The output of build_and_run().
    """
    # The headers and the libraries are those of the FFmpeg the package bundles:
    # the package version without a .postN suffix
    version = re.sub(r"\.post\d+$", "", importlib.metadata.version("torchcodec-ffmpeg"))
    assert result["header_version"] == version
    assert result["version_info"] == version
    # The libraries loaded at run time are those the headers describe
    assert result["avcodec"][0] == result["avcodec"][1]
    assert result["avformat"][0] == result["avformat"][1]
    assert result["heif"][0] == result["heif"][1]
    assert result["h264_decoder"] == 1


def test_headers() -> None:
    include_dir = Path(torchcodec_ffmpeg.get_include_dir())
    # The headers of the bundled libraries, and none of their dependencies
    assert sorted(path.name for path in include_dir.iterdir()) == [
        "libavcodec",
        "libavdevice",
        "libavfilter",
        "libavformat",
        "libavutil",
        "libheif",
        "libswresample",
        "libswscale",
    ]
    for header in [
        "libavcodec/avcodec.h",
        "libavdevice/avdevice.h",
        "libavfilter/avfilter.h",
        "libavformat/avformat.h",
        "libavutil/avutil.h",
        "libavutil/ffversion.h",
        "libswresample/swresample.h",
        "libswscale/swscale.h",
        "libheif/heif.h",
    ]:
        assert (include_dir / header).is_file(), header


def test_build_with_flags(tmp_path: Path) -> None:
    include_dir = torchcodec_ffmpeg.get_include_dir()
    library_dir = torchcodec_ffmpeg.get_library_dir()
    if sys.platform == "win32":
        cflags = [f"/I{include_dir}"]
        libs = [f"/LIBPATH:{library_dir}", *(f"{name}.lib" for name in LIBRARIES)]
    else:
        cflags = ["-I", include_dir]
        libs = ["-L", library_dir, *(f"-l{name}" for name in LIBRARIES)]
    check_result(build_and_run(tmp_path, cflags, libs))


def test_build_with_pkgconfig(tmp_path: Path) -> None:
    pkgconfig = find_tool("pkgconf", "pkg-config")
    modules = [f"lib{name}" for name in LIBRARIES]
    env = dict(os.environ, PKG_CONFIG_PATH=torchcodec_ffmpeg.get_pkgconfig_dir())
    syntax = ["--msvc-syntax"] if sys.platform == "win32" else []

    def flags(option: str) -> list[str]:
        output = subprocess.run(
            [pkgconfig, *syntax, option, *modules],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        ).stdout
        # shlex's POSIX mode would take the backslashes of Windows paths as
        # escapes
        if sys.platform == "win32":
            return split_windows_command_line(output)
        return shlex.split(output)

    cflags = flags("--cflags")
    libs = flags("--libs")
    # The flags name only the bundled libraries, and none of the libraries
    # FFmpeg itself links against
    library_dir = Path(torchcodec_ffmpeg.get_library_dir()).resolve()
    if sys.platform == "win32":
        directories = [
            flag.split(":", 1)[1] for flag in libs if flag.startswith("/libpath:")
        ]
        names = [flag for flag in libs if not flag.startswith("/libpath:")]
        assert sorted(names) == sorted(f"{name}.lib" for name in LIBRARIES)
    else:
        directories = [flag[2:] for flag in libs if flag.startswith("-L")]
        names = [flag for flag in libs if not flag.startswith("-L")]
        assert sorted(names) == sorted(f"-l{name}" for name in LIBRARIES)
    assert {Path(directory).resolve() for directory in directories} == {library_dir}
    check_result(build_and_run(tmp_path, cflags, libs))


def test_split_windows_command_line() -> None:
    # pkgconf --msvc-syntax quotes the paths with spaces in the middle of a flag
    assert split_windows_command_line(
        r'/I"C:\Program Files\pkg\include" '
        r'/libpath:"C:\Program Files\pkg\lib" avcodec.lib' + "\n"
    ) == [
        r"/IC:\Program Files\pkg\include",
        r"/libpath:C:\Program Files\pkg\lib",
        "avcodec.lib",
    ]
    # The arguments survive the quoting subprocess applies to a command on
    # Windows, including trailing backslashes and literal double quotes
    arguments = [
        r"/IC:\Program Files\pkg\include",
        "C:\\Program Files\\",
        r"C:\pkg\lib",
        'say "hi"',
        "",
    ]
    assert split_windows_command_line(subprocess.list2cmdline(arguments)) == arguments
