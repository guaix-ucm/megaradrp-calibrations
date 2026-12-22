"""Convert the bad pixel masks in FITS (format 1) to tables of defects in ECSV (format 2)

Each pixel of the FITS mask is the OR of the flags of numina DQFlag of its
defects (1 dead, 2 low response, 4 hot...), 0 for a good pixel. The table
has a row for each rectangular region of pixels with the same value: the
pixels of each value are split in runs along the columns, and the runs
with the same rows in consecutive columns are joined. The regions have no
dates, the mask applies to all the images, as the FITS mask.

The metadata of the table is stored in the header: envelope, instrument,
type, format, a new uuid, the profile of the FITS mask, empty tags, the
shape of the mask, the coordinates, the flags, a description and the
references. The mask of the table is checked to be the FITS mask.

Usage: python tools/bpm_fits_to_ecsv.py FILE [FILE ...]

Each FILE (master_bpm_PROFILE.fits.gz) gives master_bpm_PROFILE.ecsv,
the FITS file is kept (remove it with git rm).
"""

import argparse
import collections
import pathlib
import uuid

import numpy
from astropy.io import fits
from astropy.table import Table
from numina.array.defects import DefectTable
from numina.array.dqflags import flags_table, unknown_bits

DESCRIPTION = "Bad pixel mask of the MEGARA detector, regions of defects with their dates"
COORDINATES = "trimmed image, (row, column) counted from 0, both ends of the regions included"
REFERENCES = [
    {"note": "Format of the bad pixel masks", "url": "https://github.com/guaix-ucm/megaradrp/issues/436"},
    {
        "note": "Dead segment of column 2550 in rows 2056-2176",
        "url": "https://github.com/guaix-ucm/megaradrp-calibrations/issues/9",
    },
]
#: Comments of known regions, (row_start, row_end, col_start, col_end) -> comment
COMMENTS = {(2056, 2176, 2550, 2550): "column 2550, dead segment from the first row of amplifier 2"}


def regions_of(mask):
    """The rectangular regions of pixels with the same nonzero value of `mask`

    Returns a list of (row_start, row_end, col_start, col_end, value), both
    ends included, sorted.
    """
    regions = []
    for value in numpy.unique(mask[mask != 0]):
        open_runs = {}
        for col in range(mask.shape[1]):
            rows = numpy.flatnonzero(mask[:, col] == value)
            runs = set()
            if rows.size:
                breaks = numpy.flatnonzero(numpy.diff(rows) > 1)
                starts = numpy.concatenate([[rows[0]], rows[breaks + 1]])
                ends = numpy.concatenate([rows[breaks], [rows[-1]]])
                runs = {(int(r0), int(r1)) for r0, r1 in zip(starts, ends)}
            # the runs not continued in this column are closed
            for run in list(open_runs):
                if run not in runs:
                    regions.append((run[0], run[1], open_runs.pop(run), col - 1, int(value)))
            for run in runs:
                open_runs.setdefault(run, col)
        for run, col_start in open_runs.items():
            regions.append((run[0], run[1], col_start, mask.shape[1] - 1, int(value)))
    return sorted(regions)


def convert(path):
    path = pathlib.Path(path)
    with fits.open(path) as hdul:
        header = hdul[0].header
        mask = numpy.asarray(hdul[0].data).astype("int64")
        if header.get("NUMTYPE") != "MasterBPM":
            raise ValueError(f"{path}: not a MasterBPM")
        instrument = header["INSTRUME"]
        profile = header["INSCONF"]
        source_uuid = header["UUID"]
    if numpy.any(mask < 0) or unknown_bits(numpy.bitwise_or.reduce(mask, axis=None)):
        raise ValueError(f"{path}: values that are not flags of DQFlag")

    regions = regions_of(mask)
    names = ["row_start", "row_end", "col_start", "col_end", "flags"]
    columns = [[region[idx] for region in regions] for idx in range(len(names))]
    table = Table(columns, names=names, dtype=[int] * len(names))
    table["valid_from"] = numpy.array([""] * len(regions), dtype=str)
    table["valid_to"] = numpy.array([""] * len(regions), dtype=str)
    table["comment"] = [COMMENTS.get(region[:4], "") for region in regions]
    table["valid_from"].description = "Date (ISO 8601) from which the region applies, included; empty: always"
    table["valid_to"].description = "Date (ISO 8601) from which the region no longer applies; empty: still applies"
    table["flags"].description = "OR of the flags of the defects of the region"

    table.meta["envelope"] = 1
    table.meta["instrument"] = instrument
    table.meta["type"] = "MasterBPMTable"
    table.meta["format"] = 2
    table.meta["uuid"] = str(uuid.uuid4())
    table.meta["profile"] = profile
    table.meta["tags"] = {}
    table.meta["shape"] = list(mask.shape)
    table.meta["coordinates"] = COORDINATES
    table.meta["flags"] = collections.OrderedDict(flags_table())
    table.meta["description"] = DESCRIPTION
    table.meta["source"] = f"converted from {path.name}, UUID {source_uuid}"
    table.meta["references"] = REFERENCES

    dest = path.parent / (path.name.split(".")[0] + ".ecsv")
    table.write(dest, format="ascii.ecsv", overwrite=True)

    # the table gives the same mask
    if not numpy.array_equal(DefectTable.from_ecsv(dest).mask(), mask):
        raise RuntimeError(f"{dest}: the mask of the table is not the mask of {path}")
    return dest


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(args)
    for name in args.files:
        print(convert(name))


if __name__ == "__main__":
    main()
