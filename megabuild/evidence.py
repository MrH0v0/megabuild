"""Read-only MegaBuild evidence contracts. World and image boxes are inclusive."""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from enum import Enum
from math import isfinite
from types import MappingProxyType


def _integer(value, name, minimum=None):
    if type(value) is not int or (minimum is not None and value < minimum):
        raise ValueError(f'Invalid integer for {name}')
    return value


def _number(value, name):
    if type(value) not in (int, float) or (type(value) is float and not isfinite(value)):
        raise ValueError(f'Expected a finite number for {name}')
    return value


def _name(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Expected a nonempty string for {name}')
    return value


def _array(value, name):
    if not isinstance(value, (tuple, list)):
        raise ValueError(f'Expected an array for {name}')
    return value


def _names(value, name):
    names = tuple(_name(item, name) for item in _array(value, name))
    if len(set(names)) != len(names):
        raise ValueError(f'Duplicate entries in {name}')
    return names


def _coordinates(value, size, name):
    coords = tuple(_integer(n, name) for n in _array(value, name))
    if len(coords) != size:
        raise ValueError(f'Expected {size} coordinates for {name}')
    return coords


def _box(value, dimensions, name):
    box = _coordinates(value, 2 * dimensions, name)
    if any(lo > hi for lo, hi in zip(box, box[dimensions:])):
        raise ValueError(f'Inverted {name}')
    return box


def _inside(point, bounds):
    return all(lo <= v <= hi for v, lo, hi in zip(point, bounds, bounds[3:]))


def _object(value, name):
    if not isinstance(value, Mapping) or any(not isinstance(k, str) for k in value):
        raise ValueError(f'Expected an object with string keys for {name}')
    return value


def _snapshot(value):
    """Copy JSON data to immutable containers, rejecting non-JSON payloads."""
    if isinstance(value, Mapping):
        # Probe.box uses integer Y levels as the keys of its per_y histogram.
        data = {}
        for key, item in value.items():
            if type(key) is int:
                key = str(key)
            if not isinstance(key, str) or key in data:
                raise ValueError('Invalid or colliding JSON object key')
            data[key] = _snapshot(item)
        return MappingProxyType(data)
    if isinstance(value, (tuple, list)):
        return tuple(_snapshot(v) for v in value)
    if value is None or isinstance(value, (str, bool)):
        return value
    return _number(value, 'JSON data')


def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    return value


class _Record:
    def to_dict(self):
        return {f.name: _plain(getattr(self, f.name)) for f in fields(self)}


@dataclass(frozen=True)
class Observation(_Record):
    """A measured point or region in one published world revision."""

    world_revision: str
    source: str
    measured: object
    replay: Mapping
    world_xyz: tuple | None = None
    bounds: tuple | None = None

    def __post_init__(self):
        _name(self.world_revision, 'world_revision')
        _name(self.source, 'source')
        if self.world_xyz is None and self.bounds is None:
            raise ValueError('Observation needs world_xyz or bounds')
        if self.world_xyz is not None:
            object.__setattr__(self, 'world_xyz', _coordinates(self.world_xyz, 3, 'world_xyz'))
        if self.bounds is not None:
            object.__setattr__(self, 'bounds', _box(self.bounds, 3, 'bounds'))
            if self.world_xyz is not None and not _inside(self.world_xyz, self.bounds):
                raise ValueError('world_xyz outside bounds')
        object.__setattr__(self, 'measured', _snapshot(self.measured))
        object.__setattr__(self, 'replay', _snapshot(_object(self.replay, 'replay')))

    @property
    def version(self):
        return self.world_revision


EvidenceRecord = Observation


def normalize_observation(value):
    data = dict(_object(value, 'observation'))
    if 'version' in data:
        version = data.pop('version')
        if data.setdefault('world_revision', version) != version:
            raise ValueError('Conflicting version and world_revision')
    return Observation(**data)


normalize_evidence_record = normalize_observation


class SkyPolicy(str, Enum):
    OPEN_SKY = 'open_sky'
    PORTICO = 'portico'
    ARCHWAY = 'archway'


@dataclass(frozen=True)
class AirspaceSpec(_Record):
    """Heights are blocks above the road. Offsets are lateral blocks from its center."""

    sky_policy: SkyPolicy = SkyPolicy.OPEN_SKY
    min_clearance_y: int = 4
    max_check_height: int = 32
    allowed_instances: tuple = ()
    cross_section_offsets: tuple = (-1, 0, 1)
    sample_stride: int = 1

    def __post_init__(self):
        object.__setattr__(self, 'sky_policy', SkyPolicy(self.sky_policy))
        _integer(self.min_clearance_y, 'min_clearance_y', 1)
        _integer(self.max_check_height, 'max_check_height', self.min_clearance_y)
        _integer(self.sample_stride, 'sample_stride', 1)
        offsets = tuple(_integer(v, 'offset') for v in _array(self.cross_section_offsets, 'offsets'))
        if not offsets or len(set(offsets)) != len(offsets):
            raise ValueError('Expected distinct cross_section_offsets')
        object.__setattr__(self, 'cross_section_offsets', offsets)
        object.__setattr__(self, 'allowed_instances', _names(self.allowed_instances, 'allowed_instances'))


AirspacePolicy = AirspaceSpec


def normalize_airspace_spec(value):
    return AirspaceSpec(**_object(value, 'airspace'))


normalize_airspace_policy = normalize_airspace_spec


def _endpoint(value):
    if isinstance(value, Mapping):
        if value.keys() == {'xyz'}:
            return _coordinates(value['xyz'], 3, 'endpoint xyz')
        if value.keys() == {'bounds'}:
            return _box(value['bounds'], 3, 'endpoint bounds')
        raise ValueError('Expected endpoint xyz or bounds')
    if len(_array(value, 'endpoint')) == 3:
        return _coordinates(value, 3, 'endpoint xyz')
    return _box(value, 3, 'endpoint bounds')


@dataclass(frozen=True)
class EndpointSpec(_Record):
    purpose: str = ''
    expected_endpoints: tuple = ()

    def __post_init__(self):
        if self.purpose != '':
            _name(self.purpose, 'purpose')
        endpoints = tuple(_endpoint(v) for v in _array(self.expected_endpoints, 'expected_endpoints'))
        object.__setattr__(self, 'expected_endpoints', endpoints)


def normalize_endpoint_spec(value):
    return EndpointSpec(**_object(value, 'endpoint spec'))


def node_endpoint_spec(node):
    """Read declarations from a scene record. Explicit fields take precedence over meta."""
    meta = _object(node.get('meta', {}), 'meta')
    return EndpointSpec(**{
        key: node.get(key, meta.get(key)) for key in ('purpose', 'expected_endpoints')
        if key in node or key in meta
    })


def node_airspace_spec(node):
    meta = _object(node.get('meta', {}), 'meta')
    return normalize_airspace_spec(node.get('airspace', meta.get('airspace', {})))


class ReachabilityStatus(str, Enum):
    REACHABLE = 'reachable'
    UNREACHABLE = 'unreachable'
    UNDETERMINED = 'undetermined'

    @classmethod
    def from_search(cls, *, reached, touched_boundary):
        """An exhausted search proves disconnection only inside a closed search space."""
        if type(reached) is not bool or type(touched_boundary) is not bool:
            raise ValueError('Expected boolean search outcomes')
        if reached:
            return cls.REACHABLE
        return cls.UNDETERMINED if touched_boundary else cls.UNREACHABLE


normalize_reachability_status = ReachabilityStatus


@dataclass(frozen=True)
class CoverageSummary(_Record):
    """Instance counts. Each tested instance has one outcome. missing_ports counts ports."""

    expected_instances: int = 0
    tested_instances: int = 0
    missing_ports: int = 0
    reachable: int = 0
    unreachable: int = 0
    undetermined: int = 0

    def __post_init__(self):
        for f in fields(self):
            _integer(getattr(self, f.name), f.name, 0)
        if self.tested_instances > self.expected_instances:
            raise ValueError('More tested instances than expected')
        if self.tested_instances != self.reachable + self.unreachable + self.undetermined:
            raise ValueError('Outcomes must account for each tested instance')


def normalize_coverage_summary(value):
    return CoverageSummary(**_object(value, 'coverage'))


@dataclass(frozen=True)
class InstanceAttribution(_Record):
    attribution: str = 'unknown'
    instance_id: str | None = None
    candidates: tuple = ()
    writing_layers: tuple = ()

    def __post_init__(self):
        candidates = _names(self.candidates, 'candidates')
        states = {0: 'unknown', 1: 'unique'}
        owner = candidates[0] if len(candidates) == 1 else None
        if self.attribution != states.get(len(candidates), 'ambiguous') or self.instance_id != owner:
            raise ValueError('Contradictory attribution, instance_id and candidates')
        object.__setattr__(self, 'candidates', candidates)
        object.__setattr__(self, 'writing_layers', _names(self.writing_layers, 'writing_layers'))


def normalize_instance_attribution(value):
    return InstanceAttribution(**_object(value, 'instance attribution'))


def attribute_instance(world_xyz, nodes, writing_layers=()):
    """Return spatial candidates. Probe write order is evidence separate from bbox membership."""
    point = _coordinates(world_xyz, 3, 'world_xyz')
    candidates = sorted({
        _name(node['id'], 'node id') for node in nodes if _inside(point, _box(node['bbox'], 3, 'bbox'))
    })
    if len(candidates) == 1:
        return InstanceAttribution('unique', candidates[0], candidates, writing_layers)
    return InstanceAttribution('ambiguous' if candidates else 'unknown', None, candidates, writing_layers)


def _hit(value):
    """A material observation may carry a world point and an affected pixel count."""
    data = dict(_object(value, 'material hit'))
    _name(data.get('state'), 'state')
    if 'world_xyz' in data:
        data['world_xyz'] = _coordinates(data['world_xyz'], 3, 'world_xyz')
    if 'pixels' in data:
        _integer(data['pixels'], 'pixels', 0)
    return _snapshot(data)


@dataclass(frozen=True)
class VisibilityReport(_Record):
    """Block dimensions (X width, Z depth, Y height) and independent image measurements."""

    absolute_scale: Mapping
    component_ratios: Mapping
    target_visible_ratio: float
    largest_contiguous_pixels: int
    frame_bbox: tuple | None
    first_solid_occluder: Mapping | None = None
    translucent_passes: tuple = ()

    def __post_init__(self):
        scale = _object(self.absolute_scale, 'absolute_scale')
        if scale.keys() != {'width', 'depth', 'height'}:
            raise ValueError('Expected width, depth and height in blocks')
        for key, value in scale.items():
            _integer(value, key, 1)
        ratios = _object(self.component_ratios, 'component_ratios')
        for key, value in ratios.items():
            _name(key, 'component ratio name')
            if _number(value, key) < 0:
                raise ValueError('Negative component ratio')
        if not 0 <= _number(self.target_visible_ratio, 'target_visible_ratio') <= 1:
            raise ValueError('target_visible_ratio outside [0, 1]')
        _integer(self.largest_contiguous_pixels, 'largest_contiguous_pixels', 0)
        if self.frame_bbox is not None:
            frame = _box(self.frame_bbox, 2, 'frame_bbox')
            if min(frame) < 0:
                raise ValueError('Negative image coordinates')
            object.__setattr__(self, 'frame_bbox', frame)
        if self.first_solid_occluder is not None:
            object.__setattr__(self, 'first_solid_occluder', _hit(self.first_solid_occluder))
        passes = tuple(_hit(v) for v in _array(self.translucent_passes, 'translucent_passes'))
        object.__setattr__(self, 'translucent_passes', passes)
        object.__setattr__(self, 'absolute_scale', _snapshot(scale))
        object.__setattr__(self, 'component_ratios', _snapshot(ratios))


DecomposedMetrics = VisibilityReport


def normalize_visibility_report(value):
    return VisibilityReport(**_object(value, 'visibility report'))


normalize_decomposed_metrics = normalize_visibility_report
