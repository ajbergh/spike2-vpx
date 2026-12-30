"""Run the Auto POV geometry solver in a disposable Python process."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config


def main(request_path, reply_path):
    import fit

    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    width, height, tilt, eye_x, eye_y, eye_z, long_edge, short_edge = request["physical"]
    config.SCREEN_W_CM, config.SCREEN_H_CM, config.SCREEN_INCLINATION = width, height, tilt
    config.EYE = (eye_x, eye_y, eye_z)
    config.RES_LONG, config.RES_SHORT = long_edge, short_edge
    config.TOP_MARGIN_PX = round(10 * short_edge / 1080)
    config.BOTTOM_OVERSHOOT_PX = round(2 * short_edge / 1080)
    config.VPXTOOL = request["vpxtool"]
    config.WORK = request["work"]

    def readable(table, _work):
        if '"bottom"' not in fit._dims_text(table):
            raise ValueError("vpxtool could not read this table's geometry.")
        return table

    # Never launch VPX or rewrite the selected table to satisfy vpxtool.
    fit.readable_copy = readable
    result = fit.run(request["table"])
    fields = ("ini", "warnings", "notices", "stretch_axis", "stretch", "unused_px")
    response = {key: result[key] for key in fields}
    Path(reply_path).write_text(json.dumps(response), encoding="utf-8")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Exception as error:  # Report the solver's message to the app.
        sys.stderr.write(str(error))
        sys.exit(1)
