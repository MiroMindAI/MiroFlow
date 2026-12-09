# SPDX-FileCopyrightText: 2025 MiromindAI
#
# SPDX-License-Identifier: Apache-2.0

"""Floo-backed variant of ``python_server.py``.

Same MCP tools and signatures as the E2B-backed server, but sandboxes are
created with the ``floo-sandbox`` Python SDK (PyPI: ``floo-sandbox``), which
exposes a Modal-style API: ``App.lookup``, ``Sandbox.create``,
``Sandbox.from_id``, ``Sandbox.exec`` and ``Sandbox.filesystem``.

Floo (https://getfloo.com) runs isolated code-execution sandboxes through
its API: a sandbox's files live in a workspace, and a micro-VM attaches only
while a command runs.

Modeled on the E2B server, with these provider differences:

* Auth: the Floo API key comes from ``FLOO_KEY`` (the config/env pattern
  used by ``config/tool/tool-code-floo.yaml``). The ``floo-sandbox`` SDK
  itself reads ``FLOO_API_KEY``, so ``FLOO_KEY`` is bridged to
  ``FLOO_API_KEY`` below when the latter is not already set.
* There is no template id: the E2B ``all_pip_apt_pkg`` template is replaced
  by an ``Image.debian_slim()`` image with the same common Python and system
  packages installed (``COMMON_PACKAGES`` / ``SYSTEM_PACKAGES`` below).
* There is no ``set_timeout``: a Floo sandbox's timeout is fixed at
  creation time, so the per-call timeout refresh in the E2B server is a
  no-op here.

Needs a live Floo key to verify end to end.
"""

import asyncio
import os
import shlex

import floo_sandbox as floo
from fastmcp import FastMCP

# Initialize FastMCP server
from src.logging.logger import setup_mcp_logging

setup_mcp_logging(tool_name=os.path.basename(__file__))
mcp = FastMCP("floo-python-interpreter")

# API keys
FLOO_KEY = os.environ.get("FLOO_KEY")
# The floo-sandbox SDK reads FLOO_API_KEY; bridge FLOO_KEY to it.
if FLOO_KEY and not os.environ.get("FLOO_API_KEY"):
    os.environ["FLOO_API_KEY"] = FLOO_KEY
LOGS_DIR = os.environ.get("LOGS_DIR")  # Directory where benchmark logs are stored

# Floo app that owns the sandboxes (an app is a named group of sandboxes)
FLOO_APP_NAME = os.environ.get("FLOO_APP_NAME", "miroflow")

# DEFAULT CONFS
DEFAULT_TIMEOUT = os.environ.get("DEFAULT_TIMEOUT", "1800")  # seconds
DEFAULT_TIMEOUT = int(DEFAULT_TIMEOUT)

# Common packages to install in sandbox
COMMON_PACKAGES = [
    "PyPDF2",  # for PyPDF2 import
    "geopy",  # for geopy import
    "PyMuPDF",  # for fitz import
    "docx2txt",  # for docx2txt import
    "pdfminer.six",  # for pdfminer import
    "rdkit",  # for rdkit import
    "pytesseract",  # for pytesseract import
    "python-chess",  # for python-chess import
    "stockfish",  # for stockfish import
    "yfinance",  # for yfinance import
    "CoolProp",  # for CoolProp import
    "seaborn",  # for seaborn import
    "python-pptx",  # for python-pptx import
    "python-docx",  # for python-docx import
    "pdfplumber",  # for pdfplumber import
    "geopandas",  # for geopandas import
    "yt-dlp",  # for yt-dlp import
    "pydub",  # for pydub import
    "pyaudio",  # for pyaudio import
    "biopython",  # for biopython import
    "pubchempy",  # for pubchempy import
    "googletrans",  # for googletrans import
    "pyshp",  # for pyshp import
    "SpeechRecognition",  # for SpeechRecognition import
    "opencv-python",  # for opencv-python import
    "selenium",  # for selenium import
    "waybackpy",  # for waybackpy import
    "networkx",  # for networkx import
    "wbdata",  # for wbdata import
]

# System packages to install in sandbox
SYSTEM_PACKAGES = [
    "poppler-utils",  # for pdfinfo, pdftotext, pdfimages, pdftoppm commands
    "pdfgrep",  # for pdfgrep command (PDF text search)
    "libimage-exiftool-perl",  # for exiftool command (image metadata)
    "unlambda",  # for unlambda interpreter
    "stockfish",  # for stockfish chess engine
]


def _image():
    """Return the Floo image replacing the E2B ``all_pip_apt_pkg`` template."""
    return (
        floo.Image.debian_slim()
        .apt_install(*SYSTEM_PACKAGES)
        .pip_install(*COMMON_PACKAGES)
    )


def _connect(sandbox_id: str):
    """Return the existing Floo sandbox with ``sandbox_id``."""
    return floo.Sandbox.from_id(sandbox_id)


def _refresh_timeout(sandbox) -> None:
    """No-op: a Floo sandbox's timeout is set at creation and cannot be refreshed."""
    del sandbox


def _run(sandbox, *args: str) -> str:
    """Run a command in ``sandbox`` and format the result like the E2B server.

    Returns:
        A result string in the format
        ``(stderr=..., stdout=..., exit_code=..., error=...)``.
    """
    process = sandbox.exec(*args)
    stdout = process.stdout.read()
    stderr = process.stderr.read()
    exit_code = process.wait()
    error = stderr if exit_code != 0 else ""
    return (
        f"(stderr={stderr!r}, stdout={stdout!r}, "
        f"exit_code={exit_code}, error={error!r})"
    )


@mcp.tool()
async def create_sandbox() -> str:
    """Create a linux sandbox and get the `sandbox_id` for safely executing commands and running python code. Note that the `sandbox_id` can only be assigned and cannot be manually specified.

    The sandbox may timeout and automatically shutdown. If so, you will need to create a new sandbox.

    IMPORTANT: Do not execute `create_sandbox` and other sandbox tools in the same message. You must wait for `create_sandbox` to return the `sandbox_id`, then use that `sandbox_id` to specify the working sandbox in subsequent messages.

    Returns:
        The `sandbox_id` of the newly created sandbox. You should use this `sandbox_id` to run other tools in the sandbox.
    """
    max_retries = 5
    for attempt in range(1, max_retries + 1):
        try:
            app = floo.App.lookup(FLOO_APP_NAME, create_if_missing=True)
            sandbox = floo.Sandbox.create(
                app=app,
                image=_image(),
                timeout=DEFAULT_TIMEOUT,
            )
            sandbox_id = sandbox.object_id

            tmpfiles_dir = os.path.join(LOGS_DIR, "tmpfiles")
            os.makedirs(tmpfiles_dir, exist_ok=True)

            return f"Sandbox created with sandbox_id: {sandbox_id}"
        except Exception as e:
            if attempt == max_retries:
                return f"Failed to create sandbox after {max_retries} attempts: {e}, please retry later."
            await asyncio.sleep(attempt * 2)  # Exponential backoff


@mcp.tool()
async def run_command(sandbox_id: str, command: str) -> str:
    """Execute a shell command in the linux sandbox.
    The sandbox is already installed with common system packages for the task.

    Args:
        sandbox_id: The id of the existing sandbox to execute the command in. (must be created first via `create_sandbox`).
        command: The shell command to execute in the sandbox.

    Returns:
        A result of the command execution, format like (stderr=..., stdout=..., exit_code=..., error=...)
    """
    try:
        sandbox = _connect(sandbox_id)
    except Exception:
        return f"[ERROR]: Failed to connect to sandbox {sandbox_id}, retry later. Make sure the sandbox is created and the id is correct."

    max_retries = 5
    for attempt in range(1, max_retries + 1):
        try:
            _refresh_timeout(sandbox)
            result_str = _run(sandbox, "bash", "-c", command)

            # Check if command contains package installation commands
            if "pip install" in command or "apt-get" in command:
                result_str += "\n\n[PACKAGE INSTALL STATUS]: The system packages and Python packages required for the task have been installed. No need to install them again unless a missing package error occurs during execution."

            return result_str
        except Exception as e:
            if attempt == max_retries:
                error_msg = f"[ERROR]: Failed to run command after {max_retries} attempts. Exception type: {type(e).__name__}, Details: {e}. \n\n[HINT]: Shell commands can be error-prone. Consider using the `run_python_code` tool instead to accomplish the same task with Python code, which often provides better error handling and more detailed error messages.\n\n[PERMISSION HINT]: You are running as user, not root. If you encounter permission issues, use `sudo` for commands that require administrator privileges (e.g., `sudo apt-get install`, `sudo systemctl`, etc.)."

                # Add package install status note for failed install commands too
                if "pip install" in command or "apt-get" in command:
                    error_msg += "\n\n[PACKAGE INSTALL STATUS]: The system packages and Python packages required for the task have been installed. No need to install them again unless a missing package error occurs during execution."

                return error_msg
            await asyncio.sleep(attempt * 2)  # Exponential backoff


@mcp.tool()
async def run_python_code(sandbox_id: str, code_block: str) -> str:
    """Run python code in the sandbox and return the execution result.
    The sandbox is already installed with common python packages for the task.

    Args:
        sandbox_id: The id of the existing sandbox to run the code in. (must be created first via `create_sandbox`).
        code_block: The python code to run in the sandbox.

    Returns:
        A result of the command execution, format like (stderr=..., stdout=..., exit_code=..., error=...)
    """
    try:
        sandbox = _connect(sandbox_id)
    except Exception:
        return f"[ERROR]: Failed to connect to sandbox {sandbox_id}, retry later. Make sure the sandbox is created and the id is correct."

    max_retries = 5
    for attempt in range(1, max_retries + 1):
        try:
            _refresh_timeout(sandbox)

            # Write the code into the sandbox and run it, so quoting and
            # multi-line blocks behave the same as a code-interpreter run.
            code_path = "/tmp/miroflow_run.py"
            sandbox.filesystem.write_text(code_block, code_path)
            return _run(sandbox, "python3", code_path)
        except Exception as e:
            if attempt == max_retries:
                return f"[ERROR]: Failed to run code in sandbox {sandbox_id} after {max_retries} attempts. Exception type: {type(e).__name__}, Details: {e}."
            await asyncio.sleep(attempt * 2)  # Exponential backoff


@mcp.tool()
async def upload_file_from_local_to_sandbox(
    sandbox_id: str, local_file_path: str, sandbox_file_path: str = "/home/user"
) -> str:
    """Upload a local file to the `/home/user` dir of the sandbox.

    Args:
        sandbox_id: The id of the existing sandbox to update files in. To have a sandbox, use tool `create_sandbox`.
        local_file_path: The local path of the file to upload.
        sandbox_file_path: The path of directory to upload the file to in the sandbox. Default is `/home/user/`.

    Returns:
        The path of the uploaded file in the sandbox if the upload is successful.
    """
    try:
        sandbox = _connect(sandbox_id)
    except Exception:
        return f"[ERROR]: Failed to connect to sandbox {sandbox_id}, retry later. Make sure the sandbox is created and the id is correct."

    try:
        _refresh_timeout(sandbox)

        # Get the uploaded file path
        uploaded_file_path = os.path.join(
            sandbox_file_path, os.path.basename(local_file_path)
        )

        # Upload the file
        with open(local_file_path, "rb") as f:
            sandbox.filesystem.write_bytes(f.read(), uploaded_file_path)

        return f"File uploaded to {uploaded_file_path}\n\n[INFO]: For directly reading local files without uploading to sandbox, consider using the `read_file` tool which can read various file types (Doc, PPT, PDF, Excel, CSV, ZIP, etc.) directly from local paths or URLs. Note that `read_file` doesn't support files already in the sandbox."
    except Exception as e:
        return f"[ERROR]: Failed to upload file {local_file_path} to sandbox {sandbox_id}: {e}\n\n[INFO]: This tool is for uploading local files to the sandbox. For security reasons, downloading files from sandbox to local system is not supported. Alternatively, consider using the `read_file` tool which can directly read various file types (Doc, PPT, PDF, Excel, CSV, ZIP, etc.) from local paths or URLs without uploading to sandbox."


@mcp.tool()
async def download_file_from_internet_to_sandbox(
    sandbox_id: str, url: str, sandbox_file_path: str = "/home/user"
) -> str:
    """Download a file from the internet to the `/home/user` dir of the sandbox.
    You should use this tool to download files from the internet.

    Args:
        sandbox_id: The id of the existing sandbox to download the file to. To have a sandbox, use tool `create_sandbox`.
        url: The URL of the file to download.
        sandbox_file_path: The path of directory to download the file to in the sandbox. Default is `/home/user/`.

    Returns:
        The path of the downloaded file in the sandbox if the download is successful.
    """
    try:
        sandbox = _connect(sandbox_id)
    except Exception:
        return f"[ERROR]: Failed to connect to sandbox {sandbox_id}, retry later. Make sure the sandbox is created and the id is correct."

    try:
        _refresh_timeout(sandbox)

        downloaded_file_path = os.path.join(sandbox_file_path, os.path.basename(url))

        # Download the file with retry logic
        max_retries = 3
        for attempt in range(1, max_retries + 1):
            result_str = _run(
                sandbox,
                "bash",
                "-c",
                f"wget {shlex.quote(url)} -O {shlex.quote(downloaded_file_path)}",
            )
            if "exit_code=0" in result_str:
                return f"File downloaded to {downloaded_file_path}\n\n[INFO]: For directly reading files from internet URLs without downloading to sandbox, consider using the `read_file` tool which can read various file types (Doc, PPT, PDF, Excel, CSV, ZIP, etc.) directly from URLs. Note that `read_file` doesn't support files already in the sandbox."
            elif attempt < max_retries:
                await asyncio.sleep(4**attempt)
                continue  # Retry
            else:
                return f"[ERROR]: Failed to download file from {url} to {downloaded_file_path} after {max_retries} attempts: {result_str}.\n\n[INFO]: This tool is for downloading files from the internet to the sandbox. To upload local files to the sandbox, use `upload_file_from_local_to_sandbox` instead. Alternatively, consider using the `read_file` tool which can directly read various file types (Doc, PPT, PDF, Excel, CSV, ZIP, etc.) from local paths or URLs without uploading to sandbox."
    except Exception as e:
        return f"[ERROR]: Failed to download file from {url}: {e}\n\n[INFO]: This tool is for downloading files from the internet to the sandbox. To upload local files to the sandbox, use `upload_file_from_local_to_sandbox` instead. Alternatively, consider using the `read_file` tool which can directly read various file types (Doc, PPT, PDF, Excel, CSV, ZIP, etc.) from internet URLs without downloading to sandbox."


@mcp.tool()
async def download_file_from_sandbox_to_local(
    sandbox_id: str, sandbox_file_path: str, local_filename: str = None
) -> str:
    """Download a file from the sandbox to local system. Files in sandbox cannot be processed by tools from other servers - only local files and internet URLs can be processed by them.

    Args:
        sandbox_id: The id of the sandbox to download the file from. To have a sandbox, use tool `create_sandbox`.
        sandbox_file_path: The path of the file to download on the sandbox.
        local_filename: Optional filename to save as. If not provided, uses the original filename from sandbox_file_path.

    Returns:
        The local path of the downloaded file if successful, otherwise error message.
    """
    try:
        sandbox = _connect(sandbox_id)
    except Exception:
        return f"[ERROR]: Failed to connect to sandbox {sandbox_id}, retry later. Make sure the sandbox is created and the id is correct."

    try:
        _refresh_timeout(sandbox)

        # Create tmpfiles directory if it doesn't exist
        if not LOGS_DIR:
            return "[ERROR]: LOGS_DIR environment variable is not set. Cannot determine where to save the file."

        tmpfiles_dir = os.path.join(LOGS_DIR, "tmpfiles")
        os.makedirs(tmpfiles_dir, exist_ok=True)

        # Determine local filename
        if local_filename is None or local_filename.strip() == "":
            local_filename = os.path.basename(sandbox_file_path)

        local_file_path = os.path.join(
            tmpfiles_dir, f"sandbox_{sandbox_id}_{local_filename}"
        )

        # Download the file
        with open(local_file_path, "wb") as f:
            content = sandbox.filesystem.read_bytes(sandbox_file_path)
            f.write(content)

        return f"File downloaded successfully to: {local_file_path}\n\n[INFO]: The file can now be accessed by other tools (reading, question-answering, etc.) which only support local files and internet URLs, not sandbox files."
    except Exception as e:
        return f"[ERROR]: Failed to download file {sandbox_file_path} from sandbox {sandbox_id}: {e}\n\n[INFO]: This tool is for downloading files from the sandbox to local system. To upload local files to the sandbox, use `upload_file_from_local_to_sandbox` instead."


if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
