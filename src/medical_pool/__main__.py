import sys
from pathlib import Path


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: python -m medical_pool harvest CORPUS_ROOT OUT [PART] | sample FOLDER | batch SEEDED OUT N | "
              "takeforward RUN CORPUS TABLES OUT")
        return 0 if argv else 2
    cmd = argv.pop(0)
    if cmd == "harvest":
        from .harvest import harvest
        print(harvest(Path(argv[0]), Path(argv[1]), argv[2] if len(argv) > 2 else "part1"))
    elif cmd == "sample":
        from .sample import draw
        print(draw(Path(argv[0])))
    elif cmd == "batch":
        from .batch import draw_batch
        print(draw_batch(Path(argv[0]), Path(argv[1]), int(argv[2])))
    elif cmd == "takeforward":        # item C8: RUN CORPUS TABLES OUT; then give `verify` OUT, not RUN
        from .takeforward import build
        try:
            r = build(*map(Path, argv[:4]))
        except ValueError as e:
            print(e)
            return 2
        print(f"flags: {r['flags_before']}, taken forward: {r['taken_forward']}")
        for f in r["flags"]:
            print(f"{f['pair']} {f['flag_id']} {'forward' if f['taken_forward'] else 'recorded'}: {f['reason']}"
                  .encode("ascii", "replace").decode())
    else:
        raise SystemExit(f"unknown command {cmd}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
