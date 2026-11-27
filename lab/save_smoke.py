"""Stop, export, re-import, restart, and verify an isolated lab save."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import lab
from lab import mc


def hashes(world):
    return {path.relative_to(world).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in sorted(world.rglob('*')) if path.is_file() and path.name != 'session.lock'}


def main():
    with lab.lifecycle_lock():
        if not mc.is_running():
            raise RuntimeError('Start a disposable lab world first')
        with mc.loaded_area((0, 0, 0, 0)):
            result = mc.cmd('setblock 0 2031 0 minecraft:gold_block')
            assert result.startswith(('Changed the block', 'Could not set the block')), result
        print(lab.stop(), flush=True)
        name = f'save-smoke-{uuid4().hex[:8]}'
        export = lab.export_world(name)
        source = hashes(export)
        assert source == hashes(lab.WORLD)
        imported = lab.import_world(export)
        assert source == hashes(export), 'Import changed files in the source save'
        backup = Path(imported['previous_world'])
        assert source == hashes(backup), 'Previous lab world was not preserved'
        print(lab.start(), flush=True)
        assert mc.is_running()
        assert lab.PACK_ID in mc.cmd('datapack list enabled')
        assert mc.WorldReader().block(0, 2031, 0) == 'minecraft:gold_block'
        witness = dict(export=export.name, copied_files=len(source), archive=backup.name,
                       source_unchanged=True, reopened_y2031=True)
        lab.json_file(lab.STATE / 'save-smoke.json', witness)
        print(json.dumps(witness), flush=True)


if __name__ == '__main__':
    main()
