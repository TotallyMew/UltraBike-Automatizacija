"""The operator's 27 ONE rows, with blank SKUs ready to fill."""
from .workbook import FactorRow, suggested_url


def one_example_rows():
    frame = 'plento dviračio surinkimo komplektas (28")'
    with_wheels = 'plento dviračio surinkimo komplektas su ratais (28")'
    complete = 'plento dviratis (28")'
    names = [f"Factor ONE / {colour} / {frame}" for colour in ("Silverstone", "Blush", "Nimbus Grey", "Onyx Black")]
    for groupset, colours in (
        ("SRAM Red AXS + PM 2x12", ("Chrome", "Silverstone", "Blush", "Nimbus Grey", "Onyx Black")),
        ("SHIMANO Dura-Ace Di2 2x12", ("Chrome", "Blush", "Nimbus Grey", "Onyx Black")),
        ("SRAM Force AXS + PM 2x12", ("Chrome", "Silverstone", "Blush", "Nimbus Grey", "Onyx Black")),
        ("SHIMANO Ultegra Di2 2x12", ("Chrome", "Blush", "Nimbus Grey")),
    ):
        names.extend(f"Factor ONE / {groupset} / Black Inc 62 / {colour} / {complete}" for colour in colours)
    names.extend(f"Factor ONE / Black Inc 62 / {colour} / {with_wheels}" for colour in ("Chrome", "Silverstone", "Blush", "Nimbus Grey"))
    names.append(f"Factor ONE / Chrome / {frame}")
    names.append(f"Factor ONE / SHIMANO Ultegra Di2 2x12 / Black Inc 62 / Onyx Black / {complete}")
    return tuple(FactorRow("", name, suggested_url(name)) for name in names)
