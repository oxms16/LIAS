"""Configuration inspection and offline fixed-allocation observation only."""
import argparse
import json
from pathlib import Path
import sys

from .config import LiasConfig
from .classifier import RandomForest
from .engine import LiasEngine


def main(argv=None):
    parser = argparse.ArgumentParser(prog='lias')
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('validate-config', help='Validate JSON and print resolved settings')
    check.add_argument('config')
    replay = sub.add_parser('replay', help='Observe recorded fixed-allocation PC frames; no hardware actions')
    replay.add_argument('config')
    replay.add_argument('frames', help='JSONL frames with rates and monotonic timestamps')
    replay.add_argument('--output', required=True, help='New JSONL output, never overwrite a result')
    args = parser.parse_args(argv)
    try:
        config = LiasConfig.load(args.config)
        if args.command == 'validate-config':
            if config.model_path:
                RandomForest(config.model_path, config.rf_features, config.model_sha256)
            print(json.dumps(dict(config=config.to_dict(), config_sha256=config.fingerprint,
                                  detection_features=config.detection_features), indent=2))
            return 0
        engine = LiasEngine(config)
        count = 0
        # Open input first; refuse overwrites and preserve source experiment files.
        with Path(args.frames).open(encoding='utf-8-sig') as source, Path(args.output).open('x', encoding='utf-8') as out:
            for number, line in enumerate(source, 1):
                if not line.strip():
                    continue
                frame = json.loads(line)
                if frame.get('suppress_detector') or frame.get('eligible_roi') is False or frame.get('kind', 'main') != 'main':
                    continue
                observation = engine.observe(frame, observer=True)
                out.write(json.dumps(dict(source_line=number, **observation), allow_nan=False) + '\n')
                count += 1
        print(json.dumps(dict(frames=count, output=str(Path(args.output).resolve()),
                              mode='fixed_allocation_observer', hardware_executed=False)))
        return 0
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        print(f'lias: {error}', file=sys.stderr)
        return 2
