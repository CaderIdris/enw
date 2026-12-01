"""Entrypoint for enw."""
import argparse
import enum
import io
from pathlib import Path
import sqlite3 as sql
import tarfile
from typing import TYPE_CHECKING

from enw.config import load_config
from enw.custom import em27 as gemma
import enw.generate as gen

if TYPE_CHECKING:
    from enw.types import EnwConfig


class Subcommand(enum.StrEnum):
    """All valid subcommands."""

    build = "BUILD"

class BuildType(enum.StrEnum):
    """All valid build types."""

    site = "SITE"
    satellite = "SATELLITE"
    gemma = "GEMMA"

def determine_build_type(config: EnwConfig) -> BuildType:
    """Determine which type of NAME run it is.

    Parameters
    ----------
    config : EnwConfig
        The configuration of the run.

    Returns
    -------
    BuildType
        Which type of NAME run it is.

    """
    if "GEMMA" in config:
        return BuildType.gemma
    return BuildType.site

def parse_default_args() -> argparse.Namespace:
    """Parse command line arguments.

    Returns
    -------
    argparse.Namespace
        Parsed arguments.

    """
    arg_parser = argparse.ArgumentParser(
        prog="Enw - Easy Name Wizard",
        description=(
            "Run and process NAME Input header files."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    subparsers = arg_parser.add_subparsers(
        title="subcommands",
        description="Enw functions",
        required=True
    )

    build_subparser = subparsers.add_parser(
        "build",
        help="Create NAME Input header files from a config file."
    )
    build_subparser.set_defaults(func=Subcommand.build)
    build_subparser.add_argument(
        "config",
        type=Path,
        help="Path to the config file.",
        metavar="path/to/config.toml",
    )

    build_subparser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Folder to save output header files to.",
        default="./",
        metavar="DIRECTORY",
        dest="output"
    )

    return arg_parser.parse_args()


def enw() -> None:
    """Acts as the main entry point for enw.

    TODO: Description of different subcommands.
    """
    args = parse_default_args()

    match args.func:
        case Subcommand.build:
            build(
                config_file=args.config,
                output=args.output
            )


def write_to_tar(
    tar: tarfile.TarFile,
    file_path: str,
    contents: str,
) -> None:
    """Write provided contents to a file in a tar archive.

    Parameters
    ----------
    tar : tarfile.TarFile
        Opened context manager for tar archive.
    file_path : str
        Path to file within tar archive.
    contents : str
        Contents to write to the file

    """
    info = tarfile.TarInfo(file_path)
    contents_io = io.BytesIO(contents.encode("utf-8"))
    info.size = contents_io.getbuffer().nbytes
    tar.addfile(info, contents_io)


def build(config_file: Path, output: Path) -> None:
    """Subcommand of enw, creates input header files from config.

    TODO: Description of different build types.

    Parameters
    ----------
    config_file : Path
        Path to the config file.
    output : Path
        Where to save the archive to.

    """
    config = load_config(config_file)
    build_type = determine_build_type(config)
    match build_type:
        case BuildType.site:
            build_site(config, output)
        case BuildType.satellite:
            raise NotImplementedError()
        case BuildType.gemma:
            build_gemma(config, output)


def build_site(config: EnwConfig, output: Path) -> None:
    """Create input header files for site runs.

    Parameters
    ----------
    config : EnwConfig
        Parsed and error checked config file.
    output : Path
        Where to save the header files.

    """
    tar_path = output / f"{config["Main"]["name"]}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tar:
        #INFO: Run input file
        run_file = gen.main.base(config)
        write_to_tar(
            tar,
            "Input Files/Configuration/Run.txt",
            run_file
        )
        #INFO: Spatial input file
        spatial_file = gen.spatial.site(config)
        write_to_tar(
            tar,
            "Input Files/Configuration/Spatial.txt",
            spatial_file
        )
        #INFO: Output input file (isn't that a mouthful)
        output_file = gen.output.site(config)
        write_to_tar(
            tar,
            "Input Files/Configuration/Output.txt",
            output_file
        )
        #INFO: Generate splits
        splits = gen.run.site(config)
        for (
            index, (split_date, split_contents)
        ) in enumerate(splits.items(), start=1):
            write_to_tar(
                tar,
                f"Input Files/Splits/{split_date}.txt",
                split_contents
            )
            input_file_list = [
                "./Input Files/Configuration/Run.txt",
                "./Input Files/Configuration/Spatial.txt",
                "./Input Files/Configuration/Output.txt",
                "./Input Files/Met/MK4.txt",
                "./Input Files/Met/MK11.txt",
                "./Input Files/Met/MoreMet.txt",
                f"./Input Files/Splits/{split_date}.txt"
            ]
            input_contents = gen.input_files.input_files(input_file_list)
            write_to_tar(
                tar,
                f"Input Files/{index}.txt",
                input_contents
            )
        for met in ("MK4", "MK11", "MoreMet"):
            write_to_tar(
                tar,
                f"Input Files/Met/{met}.txt",
                config[met]
            )


TEMP_GEMMA_SQL_PATH = Path("/Users/idris/temp/enw_gemma")
TEMP_GEMMA_NETCDF_PATH = Path(
    "/Users/idris/Misc/Data/SN203/New/netcdf_data_v4/"
)
TEMP_GEMMA_SITE_NAME = [
    "cardiff"
]
TEMP_GEMMA_SPECIES = "CH4"


def build_gemma(config: EnwConfig, output: Path) -> None:
    """Create input header files for gemma runs.

    Parameters
    ----------
    config : EnwConfig
        Parsed and error checked config file.
    output : Path
        Where to save the header files.

    """
    config["GEMMA"] = {
        "Paths": {
            "SQL": TEMP_GEMMA_SQL_PATH,
            "NetCDF": TEMP_GEMMA_NETCDF_PATH
        },
        "Sites": TEMP_GEMMA_SITE_NAME,
        "Species": TEMP_GEMMA_SPECIES,
        "Height": 20000
    }
    config["GEMMA"]["Paths"]["SQL"].mkdir(exist_ok=True, parents=True)
    if not config["GEMMA"]["Paths"]["SQL"].exists():
        msg = "Provided path to NetCDF files does not exists."
        raise ValueError(msg)

    sql_path = config["GEMMA"]["Paths"]["SQL"] / "gemma.sql"
    conn = sql.connect(sql_path)

    gemma.from_fs(
        config["GEMMA"]["Paths"]["NetCDF"],
        conn,
        config["GEMMA"]["Species"],
        config["GEMMA"]["Sites"],
        config["Main"]["start_time"],
        config["Main"]["end_time"]
    )

    tar_path = output / f"{config["Main"]["name"]}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tar:
        #INFO: Run input file
        run_file = gen.main.base(config)
        write_to_tar(
            tar,
            "Input Files/Configuration/Run.txt",
            run_file
        )
        #INFO: Spatial input file
        spatial_file = gen.spatial.gemma(config)
        write_to_tar(
            tar,
            "Input Files/Configuration/Spatial.txt",
            spatial_file
        )
        #INFO: Output input file (isn't that a mouthful)
        output_file = gen.output.site(config)
        write_to_tar(
            tar,
            "Input Files/Configuration/Output.txt",
            output_file
        )
        #INFO: Generate splits
        splits = gen.run.gemma(config, conn)
        for (
            index, (split_date, split_contents)
        ) in enumerate(splits.items(), start=1):
            write_to_tar(
                tar,
                f"Input Files/Splits/{split_date}.txt",
                split_contents
            )
            input_file_list = [
                "./Input Files/Configuration/Run.txt",
                "./Input Files/Configuration/Spatial.txt",
                "./Input Files/Configuration/Output.txt",
                "./Input Files/Met/MK4.txt",
                "./Input Files/Met/MK11.txt",
                "./Input Files/Met/MoreMet.txt",
                f"./Input Files/Splits/{split_date}.txt"
            ]
            input_contents = gen.input_files.input_files(input_file_list)
            write_to_tar(
                tar,
                f"Input Files/{index}.txt",
                input_contents
            )
        for met in ("MK4", "MK11", "MoreMet"):
            write_to_tar(
                tar,
                f"Input Files/Met/{met}.txt",
                config[met]
            )
