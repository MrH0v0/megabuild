"""Attribute RCON save time to Vanilla's save command and storage phases with JFR."""

from bisect import bisect_left
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess


SAVE = 'net.minecraft.server.commands.SaveAllCommand.saveAll'
METHODS = {
    SAVE: 'server_save',
    'net.minecraft.server.level.ChunkMap.saveAllChunks': 'chunk_save',
    'net.minecraft.world.level.chunk.storage.SerializableChunkData.copyOf': 'chunk_snapshot',
    'net.minecraft.world.level.chunk.storage.SerializableChunkData.write': 'chunk_nbt',
    'net.minecraft.world.level.chunk.storage.RegionFileStorage.write': 'region_write',
    'net.minecraft.world.level.chunk.storage.RegionFileStorage.flush': 'region_flush',
    'net.minecraft.world.level.storage.LevelStorageSource$LevelStorageAccess.saveDataTag': 'level_data',
}


def prepare(java, directory):
    jfr = java.with_name('jfr' + java.suffix)
    recording = directory / 'save-flush.jfr'
    config = directory / 'save-flush.jfc'
    filters = ';'.join(method.rsplit('.', 1)[0] + '::' + method.rsplit('.', 1)[1] for method in METHODS)
    subprocess.run([
        str(jfr), 'configure', '--output', str(config), f'method-trace={filters}',
        'jdk.MethodTrace#stackTrace=false', 'jdk.FileForce#threshold=0ms',
        'jdk.FileForce#stackTrace=false', 'jdk.FileWrite#threshold=0ms',
        'jdk.FileWrite#stackTrace=false', 'jdk.FileWrite#throttle=off',
    ], check=True, capture_output=True)
    return f'-XX:StartFlightRecording=settings={config},filename={recording},dumponexit=true', jfr, recording


def duration(text):
    parts = re.fullmatch(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?', text).groups()
    hours, minutes, seconds = (float(part or 0) for part in parts)
    return hours * 3600 + minutes * 60 + seconds


def union_seconds(intervals):
    until = total = 0.0
    for start, end in sorted(intervals):
        total += max(0.0, end - max(start, until))
        until = max(until, end)
    return total


def summarize(jfr, recording, samples):
    raw = recording.with_suffix('.events.json')
    with raw.open('wb') as handle:
        subprocess.run([str(jfr), 'print', '--json', '--events', 'jdk.MethodTrace,jdk.FileForce,jdk.FileWrite',
                        str(recording)], check=True, stdout=handle)
    trace = json.loads(raw.read_bytes())['recording']['events']
    events = []
    for item in trace:
        values = item['values']
        if item['type'] == 'jdk.MethodTrace':
            method = values['method']
            name = METHODS.get(method['type']['name'].replace('/', '.') + '.' + method['name'])
        else:
            path = (values.get('path') or '').lower()
            region = path.endswith(('.mca', '.mcc'))
            name = ('region_' if region else 'other_') + (
                'force' if item['type'] == 'jdk.FileForce' else 'file_write'
            )
        if name:
            started = datetime.fromisoformat(values['startTime']).timestamp()
            events.append((started, started + duration(values['duration']), name))
    saves = sorted((start, end) for start, end, key in events if key == 'server_save')
    assert len(saves) == len(samples), (len(saves), len(samples))
    by_kind = {name: {'count': 0, 'seconds': Counter(), 'events': Counter()}
               for name in ('save_geometry', 'save_tickets')}
    ends = [end for _, end in saves]
    intervals = [{} for _ in saves]
    for start, end, name in events:
        if name == 'server_save':
            continue
        index = bisect_left(ends, start)
        if index == len(saves):
            continue
        left, right = saves[index]
        if start >= left and end <= right + 0.000002:
            phases = intervals[index]
            phases.setdefault(name, []).append((start, min(end, right)))
    for (left, right), (kind, roundtrip), timing in zip(saves, samples, intervals):
        entry = by_kind[kind]
        entry['count'] += 1
        entry['seconds']['rcon'] += roundtrip
        entry['seconds']['server_save'] += right - left
        for key, spans in timing.items():
            entry['events'][key] += len(spans)
            entry['seconds'][key] += union_seconds(spans)
    for entry in by_kind.values():
        seconds = entry['seconds']
        seconds['outside_server_save'] = seconds['rcon'] - seconds['server_save']
        entry['seconds'] = {key: round(value, 6) for key, value in seconds.items()}
    return by_kind
