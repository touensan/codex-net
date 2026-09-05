#!/usr/bin/env python3
"""Install/uninstall per-user Codex Net launchers without changing shell profiles."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from codex_net import DOMAINS, read_private, save_config


def install(binary, bin_dir, data_dir, config, replace=False):
    binary, bin_dir, data_dir, config = [Path(p).expanduser().absolute() for p in (binary, bin_dir, data_dir, config)]
    binary = binary.resolve(strict=True)
    with binary.open('rb') as source:
        if source.read(4) != b'\x7fELF':
            raise ValueError('--binary must point to the official Linux ELF executable, not an npm or proxy wrapper')
    if data_dir.exists():
        raise ValueError('Installation directory already exists; uninstall launchers before reinstalling')
    entries = [bin_dir/'codex', bin_dir/'codex-net']
    if any(os.path.lexists(p) for p in entries) and not replace:
        raise ValueError('Existing launcher found; use --replace to back it up')
    if any(p.is_dir() and not p.is_symlink() for p in entries):
        raise ValueError('Refusing to replace a directory')
    native = data_dir/'native/codex'
    if config.exists():
        existing = json.loads(read_private(config))
        if Path(existing['binary']).expanduser().resolve() != native.resolve():
            raise ValueError('Existing configuration belongs to a different installation')
    bin_dir.mkdir(parents=True, exist_ok=True)
    data_dir.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.codex-net-install-', dir=str(data_dir.parent)))
    restored = []
    created_config = False
    published = False
    try:
        (stage/'native').mkdir()
        shutil.copy2(binary, stage/'native/codex')
        (stage/'native/codex').chmod(0o755)
        shutil.copy2(Path(__file__).with_name('codex_net.py'), stage/'codex_net.py')
        (stage/'codex_net.py').chmod(0o755)
        stage.rename(data_dir)
        published = True
        if not config.exists():
            save_config(config, {'binary': str(native), 'codex_home': os.environ.get('CODEX_HOME', str(Path.home()/'.codex')),
                                 'nodes': {}, 'active_node': None, 'allowed_domains': DOMAINS})
            created_config = True
        for entry in entries:
            backup = None
            if os.path.lexists(entry):
                backup = entry.with_name(entry.name+'.before-codex-net-'+str(time.time_ns()))
                entry.rename(backup)
            restored.append((entry, backup))
            entry.symlink_to(data_dir/'codex_net.py')
        save_config(data_dir/'install.json', {'entries': [[str(a), str(b) if b else None] for a,b in restored],
                                            'config': str(config)})
    except BaseException:
        for entry, backup in reversed(restored):
            if entry.is_symlink() and Path(os.readlink(entry)) == data_dir/'codex_net.py':
                entry.unlink()
            if backup is not None:
                backup.rename(entry)
        if created_config:
            config.unlink()
        shutil.rmtree(data_dir if published else stage)
        raise
    print('Installed:', entries[0])
    print('Configuration:', config)
    print('Put the bin directory first in your SSH login PATH. Configure a node before running codex.')


def uninstall(data_dir):
    data_dir = Path(data_dir).expanduser().absolute()
    manifest = json.loads(read_private(data_dir/'install.json'))
    entries = [(Path(a), Path(b) if b else None) for a,b in manifest['entries']]
    for entry, backup in entries:
        if not entry.is_symlink() or Path(os.readlink(entry)) != data_dir/'codex_net.py':
            raise ValueError('Launcher changed since installation; refusing to overwrite it')
        if backup is not None and not os.path.lexists(backup):
            raise ValueError('Original launcher backup missing')
    archive = data_dir.with_name(data_dir.name+'.uninstalled-'+str(time.time_ns()))
    for entry, backup in entries:
        entry.unlink()
        if backup is not None:
            backup.rename(entry)
    data_dir.rename(archive)
    print('Launchers restored. Installation archived at:', archive)
    print('Codex sessions, credentials and proxy configuration retained. Stop active Codex processes before uninstalling.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', help='Path to an already downloaded official Linux Codex executable')
    parser.add_argument('--bin-dir', default=str(Path.home()/'.local/bin'))
    parser.add_argument('--data-dir', default=str(Path.home()/'.local/share/codex-net'))
    parser.add_argument('--replace', action='store_true', help='Back up and replace existing launchers')
    parser.add_argument('--uninstall', action='store_true', help='Restore previous launchers; preserve data')
    args = parser.parse_args()
    if sys.platform != 'linux':
        parser.error('Run this installer on the target Linux server (WSL is supported for testing)')
    config = os.environ.get('CODEX_NET_CONFIG', str(Path.home()/'.config/codex-net/config.json'))
    if args.uninstall:
        uninstall(args.data_dir)
    elif not args.binary:
        parser.error('--binary is required')
    else:
        install(args.binary, args.bin_dir, args.data_dir, config, args.replace)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        print('codex-net installer:', error, file=sys.stderr)
        sys.exit(2)
