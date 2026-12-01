"""Generate run blocks."""
import datetime as dt
from typing import cast, TYPE_CHECKING

import enw.block as block
from enw.custom.em27 import select_data
from enw.utils import get_timedelta, dt_to_name_string, logger

if TYPE_CHECKING:
    import sqlite3 as sql
    from enw.types import EnwConfig

def site(config: EnwConfig) -> dict[str, str]:
    """Generate run blocks for site runs.

    Parameters
    ----------
    config : EnwConfig
        Complete config for Enw.

    Returns
    -------
    dict[str, str]
        NAME input header files split by date.

    """
    splits = {}
    duration = config["Main"]["end_time"] - config["Main"]["start_time"]
    split_by_td = get_timedelta(config["Main"]["split_by"])
    time_step_td = get_timedelta(config["Main"]["time_step"])

    num_splits = duration // split_by_td
    num_steps = split_by_td // time_step_td

    species_uses = {
        k: v["uses"] for k, v in config["Species"].items()
    }
    species = config["Species"].copy()
    for v in species.values():
        if "uses" in v:
            v.pop("uses")

    num_digits_steps = len(str(num_steps))

    for split in range(num_splits):
        time = config["Main"]["start_time"] + (split_by_td * split)
        end_time = time + split_by_td
        max_age_td = get_timedelta(config["Main"]["max_age"])
        num_tgrid_steps = ((split_by_td + max_age_td) // time_step_td) + 1

        earliest = time - max_age_td

        grids = {
            "TGridEnd": {
                "t_num": 1,
                "t_spacing": config["Main"]["time_step"],
                "t_min": dt_to_name_string(earliest)
            },
            "TGridRun": {
                "t_num": num_tgrid_steps,
                "t_spacing": config["Main"]["time_step"],
                "t_min": dt_to_name_string(end_time)
            }
        }
        temporal_grids = block.TemporalGrids.setup(rows=grids)

        species_step = {}
        species_uses_step = {}
        sources = {}
        or_fields = {}


        for step in range(num_steps):
            start_time = time + (time_step_td * (step + 1))
            end_time = time + (time_step_td * step)
            species_step = species_step | {
                f"{k}_{step:0{num_digits_steps}}": v
                for k, v in species.items()
            }
            species_uses_step = species_uses_step | {
                f"{k}_{step:0{num_digits_steps}}": v
                for k, v in species_uses.items()
            }
            sources = sources | {
                f"{species_name}_{location}_{step:0{num_digits_steps}}": {
                    "shape": "Cuboid",
                    "set_of_locations": "Receptor Locations",
                    "location": location,
                    "h_coord": config["CoordinateSystems"]["horizontal"][0],
                    "z_coord": config["CoordinateSystems"]["vertical"][0],
                    "z": float(config["Locations"][location]["inlet_height"]),
                    "dh_metres": True,
                    "dz_metres": True,
                    "dx": 0,
                    "dy": 0,
                    "dz": 20,
                    "angle": 0,
                    "source_strength": (
                        f"{species_name}_{step:0{num_digits_steps}} 1.0 g/s"
                    ),
                    "plume_rise": False,
                    "temperature": 0,
                    "volume_flow_rate": 0,
                    "num_particles": 20000,
                    "max_age": "infinity",
                    "top_hat": True,
                    "start_time": dt_to_name_string(start_time),
                    "stop_time": dt_to_name_string(end_time)
                }
                for location in config["Locations"]
                for species_name in species
            }
            or_fields = or_fields | {
                (
                    f"{or_name}_{species_name}_{location}_"
                    f"{step:0{num_digits_steps}}"
                ): (
                    or_row |
                    {
                        "source": (
                            f"{species_name}_{location}_{step:0{num_digits_steps}}"
                        ),
                        "species": (
                            f"{species_name}_{step:0{num_digits_steps}}"
                        ),
                        "h_grid": next(iter(config["HorizontalGrid"])),
                        "z_grid": "VGrid1",
                        "t_grid": "TGridEnd",
                        "output_group": location
                    }
                )
                for location in config["Locations"]
                for species_name in species
                for or_name, or_row in (
                    config["OutputRequirements"]["Run"].items()
                )
            }

        _species = block.Species.setup(rows=species_step)
        _species_uses = block.SpeciesUses.setup(rows=species_uses_step)
        _sources = block.Sources.setup(rows=sources)
        _fields = block.Fields.setup(rows=or_fields)
        splits[time.strftime("%Y%m%d%H%M%S")] = "\n\n".join([
            str(temporal_grids),
            str(_fields),
            str(_species),
            str(_species_uses),
            str(_sources)
        ])
    return splits


def gemma(config: EnwConfig, conn: sql.Connection) -> dict[str, str]:
    """Generate run blocks for site runs.

    Parameters
    ----------
    config : EnwConfig
        Complete config for Enw.

    Returns
    -------
    dict[str, str]
        NAME input header files split by date.

    """
    splits = {}
    duration = config["Main"]["end_time"] - config["Main"]["start_time"]
    split_by_td = get_timedelta(config["Main"]["split_by"])
    time_step_td = get_timedelta(config["Main"]["time_step"])

    num_splits = duration // split_by_td
    max_num_steps = split_by_td // time_step_td

    species_uses = {
        k: v["uses"] for k, v in config["Species"].items()
    }
    species = config["Species"].copy()
    for v in species.values():
        if "uses" in v:
            v.pop("uses")

    num_digits_steps = len(str(max_num_steps))

    for split in range(num_splits):
        time = config["Main"]["start_time"] + (split_by_td * split)
        end_time = time + split_by_td
        max_age_td = get_timedelta(config["Main"]["max_age"])
        agg_td = get_timedelta(config["Main"]["time_step"])
        num_tgrid_steps = ((split_by_td + max_age_td) // time_step_td) + 1

        steps = select_data(
            conn,
            start_time=time,
            end_time=end_time,
            height_limit=config["GEMMA"]["Height"],
            time_agg=agg_td,
            sites=config["GEMMA"]["Sites"],
            species=config["GEMMA"]["Species"]
        )
        if not steps:
            continue

        #INFO: EM27 data is only available in daylight, so the run starts at
        # the latest release rather than the end of the split. The footprint
        # integration has to end at the start of the run, otherwise NAME
        # outputs nothing.
        latest = max(
            dt.datetime.strptime(step["datetime"], "%Y-%m-%d %H:%M:%S")
            for step in steps
        ) + agg_td
        earliest = latest - split_by_td - max_age_td

        grids = {
            "TGridEnd": {
                "t_num": 1,
                "t_spacing": config["Main"]["time_step"],
                "t_min": dt_to_name_string(earliest)
            },
            "TGridRun": {
                "t_num": num_tgrid_steps,
                "t_spacing": config["Main"]["time_step"],
                "t_min": dt_to_name_string(end_time)
            }
        }
        temporal_grids = block.TemporalGrids.setup(rows=grids)

        species_step = {}
        species_uses_step = {}
        sources = {}
        or_fields = {}

        times = {
            v: k
            for k, v in
            dict(
                enumerate(sorted({step["datetime"] for step in steps}))
            ).items()
        }

        for step, step_info in enumerate(steps):
            end_time = dt.datetime.strptime(
                step_info["datetime"],
                "%Y-%m-%d %H:%M:%S"
            )
            time_step = times[step_info["datetime"]]
            start_time = end_time + agg_td

            location = step_info["site_name"]
            height = step_info["height"]
            _species = step_info["species"]
            _height_counts = cast("int", step_info["COUNT_heights"])
            for k, v in species.items():
                _species_key = (
                    f"{k}_{_species}_{time_step:0{num_digits_steps}}"
                )
                if _species_key in species_step:
                    continue
                species_step = species_step | {
                    _species_key: v
                }
                species_uses_step = species_uses_step | {
                    _species_key: species_uses[k]
                }
            sources = sources | {
                (
                    f"{species_name}_{_species}_{location}"
                    f"_{step:0{num_digits_steps}}"
                ): {
                    "shape": "Cuboid",
                    "x": step_info["longitude"],
                    "y": step_info["latitude"],
                    "h_coord": config["CoordinateSystems"]["horizontal"][0],
                    "z_coord": "m asl",
                    "z": height,
                    "dh_metres": True,
                    "dz_metres": True,
                    "dx": 0,
                    "dy": 0,
                    "dz": 20,
                    "angle": 0,
                    "source_strength": (
                        f"{species_name}_{_species}"
                        f"_{time_step:0{num_digits_steps}}"
                        f" {step_info["source_strength"]} g/s"
                    ),
                    "plume_rise": False,
                    "temperature": 0,
                    "volume_flow_rate": 0,
                    "num_particles": 20000 // _height_counts,
                    "max_age": "infinity",
                    "top_hat": True,
                    "start_time": dt_to_name_string(start_time),
                    "stop_time": dt_to_name_string(end_time)
                }
                for species_name in species
            }
            or_fields = or_fields | {
                (
                    f"{or_name}_{species_name}_{location}_"
                    f"{step:0{num_digits_steps}}"
                ): (
                    or_row |
                    {
                        "source": (
                            f"{species_name}_{_species}_"
                            f"{location}_{step:0{num_digits_steps}}"
                        ),
                        "species": (
                            f"{species_name}_{_species}_{time_step:0{num_digits_steps}}"
                        ),
                        "h_grid": next(iter(config["HorizontalGrid"])),
                        "z_grid": "VGrid1",
                        "t_grid": "TGridEnd",
                        "output_group": location
                    }
                )
                for species_name in species
                for or_name, or_row in (
                    config["OutputRequirements"]["Run"].items()
                )
            }

        _species = block.Species.setup(rows=species_step)
        _species_uses = block.SpeciesUses.setup(rows=species_uses_step)
        _sources = block.Sources.setup(rows=sources)
        _fields = block.Fields.setup(rows=or_fields)
        splits[time.strftime("%Y%m%d%H%M%S")] = "\n\n".join([
            str(temporal_grids),
            str(_fields),
            str(_species),
            str(_species_uses),
            str(_sources)
        ])
    return splits


