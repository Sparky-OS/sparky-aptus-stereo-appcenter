# SPDX-FileCopyrightText: 2026 Daniel Ramos (Capitain Jack)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The packages npm would install for a maker's package, read from the registry's own records before npm runs.

A card says what an install will download before anything is fetched, and npm is often not on the computer yet when the
card is drawn (Node.js and npm are the entry's tools). So the tree is read here the way npm reads it: for each dependency
the registry's `latest` tag when it satisfies the range, otherwise the highest version that does (npm-pick-manifest); a
version already chosen for that name is used again when it satisfies the range (npm places one copy where it can); an
optional dependency whose os, cpu or libc excludes this computer is left out, as npm leaves it out; a peer dependency
that is not optional is installed, as npm 7 and later install it. Each tarball's length is read with a one-byte ranged
GET (the registry's HEAD answer names no length). Ranges follow node-semver: ||, hyphen ranges, x-ranges, ~ and ^, the
comparators, and its rule that a prerelease satisfies a range only through a comparator on the same version.
"""
import re

PART = r'(?:0|[1-9]\d*|[xX*])'
VERSION = re.compile(r'^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$')
PARTIAL = re.compile(rf'^v?({PART})(?:\.({PART})(?:\.({PART})(?:-([0-9A-Za-z.-]+))?)?)?(?:\+[0-9A-Za-z.-]+)?$')
COMPARATOR = re.compile(r'^(<=|>=|<|>|=|~>|~|\^)?\s*(.*)$')


class Unsupported(ValueError):
    """A dependency names something that is not a registry range (a git or file address, an alias, a URL)."""


def parse(text):
    """A version as a sortable key: (major, minor, patch, prerelease) with node-semver's prerelease order."""
    match = VERSION.match(text.strip())
    if not match:
        raise ValueError(text)
    pre = tuple((0, int(part), '') if part.isdigit() else (1, 0, part) for part in (match[4] or '').split('.') if part)
    return (int(match[1]), int(match[2]), int(match[3]), pre)


def key(version):
    """Sort key: a release sorts after its prereleases."""
    major, minor, patch, pre = version
    return (major, minor, patch, 0 if pre else 1, pre)


def lower(a, b):
    return key(a) < key(b)


def wild(part):
    return part is None or part in ('x', 'X', '*')


def partial(text):
    match = PARTIAL.match(text.strip())
    if not match:
        raise Unsupported(text)
    major, minor, patch, pre = match[1], match[2], match[3], match[4]
    return major, minor, patch, pre


def floor(major, minor, patch, pre):
    """The lowest version a partial names: 1.2 -> 1.2.0."""
    return parse(f'{major}.{minor if not wild(minor) else 0}.{patch if not wild(patch) else 0}' + (f'-{pre}' if pre else ''))


def zero(major, minor, patch):
    """X.Y.Z-0: the lowest version of X.Y.Z, prereleases included, as node-semver writes an exclusive upper bound."""
    return parse(f'{major}.{minor}.{patch}-0')


def desugar(text):
    """One comparator of a range as (operator, version) pairs; [] matches any release."""
    text = text.strip()
    if text in ('', '*', 'x', 'X'):
        return []
    match = COMPARATOR.match(text)
    operator, rest = match[1] or '', match[2].strip()
    major, minor, patch, pre = partial(rest)
    if wild(major):
        return [] if operator in ('', '=', '>=', '<=', '^', '~') else [('<', parse('0.0.0-0'))]
    major = int(major)
    if operator in ('~', '~>'):
        if wild(minor):
            return [('>=', floor(major, 0, 0, None)), ('<', zero(major + 1, 0, 0))]
        return [('>=', floor(major, minor, patch, pre)), ('<', zero(major, int(minor) + 1, 0))]
    if operator == '^':
        if wild(minor):
            return [('>=', floor(major, 0, 0, None)), ('<', zero(major + 1, 0, 0))]
        minor = int(minor)
        if wild(patch):
            if major:
                return [('>=', floor(major, minor, 0, None)), ('<', zero(major + 1, 0, 0))]
            return [('>=', floor(0, minor, 0, None)), ('<', zero(0, minor + 1, 0))]
        patch = int(patch)
        start = ('>=', floor(major, minor, patch, pre))
        if major:
            return [start, ('<', zero(major + 1, 0, 0))]
        if minor:
            return [start, ('<', zero(0, minor + 1, 0))]
        return [start, ('<', zero(0, 0, patch + 1))]
    if wild(minor) or wild(patch):
        # an x-range or a partial with an operator
        if wild(minor):
            low, high = floor(major, 0, 0, None), zero(major + 1, 0, 0)
        else:
            low, high = floor(major, minor, 0, None), zero(major, int(minor) + 1, 0)
        if operator in ('', '='):
            return [('>=', low), ('<', high)]
        if operator == '>':
            return [('>=', high)]
        if operator == '>=':
            return [('>=', low)]
        if operator == '<':
            return [('<', zero(*low[:3]))]
        return [('<', high)]
    return [(operator or '=', floor(major, minor, patch, pre))]


def compile_range(text):
    """A range as a list of comparator sets (each a list of (operator, version))."""
    text = (text or '').strip()
    if re.match(r'^(npm:|git[+:]|https?:|file:|link:|workspace:|github:|[\w.-]+/[\w.-]+(#|$))', text):
        raise Unsupported(text)
    sets = []
    for alternative in text.split('||'):
        alternative = alternative.strip()
        hyphen = re.fullmatch(r'(\S+)\s+-\s+(\S+)', alternative)
        if hyphen:
            low, high = partial(hyphen[1]), partial(hyphen[2])
            comparators = [] if wild(low[0]) else [('>=', floor(*low))]
            if not wild(high[0]):
                if wild(high[1]):
                    comparators.append(('<', zero(int(high[0]) + 1, 0, 0)))
                elif wild(high[2]):
                    comparators.append(('<', zero(high[0], int(high[1]) + 1, 0)))
                else:
                    comparators.append(('<=', floor(*high)))
            sets.append(comparators)
            continue
        # "> = 1.2" and ">= 1.2" are one comparator; split on blanks that do not follow an operator
        words = re.sub(r'(<=|>=|<|>|=|~>|~|\^)\s+', r'\1', alternative).split()
        comparators = []
        for word in words or ['']:
            comparators.extend(desugar(word))
        sets.append(comparators)
    return sets


def test(version, operator, bound):
    if operator == '=':
        return key(version) == key(bound)
    if operator == '<':
        return key(version) < key(bound)
    if operator == '<=':
        return key(version) <= key(bound)
    if operator == '>':
        return key(version) > key(bound)
    return key(version) >= key(bound)


def satisfies(text, range_text, sets=None):
    """Whether the version TEXT satisfies the range, by node-semver's rules (no includePrerelease)."""
    try:
        version = parse(text)
    except ValueError:
        return False
    for comparators in (sets if sets is not None else compile_range(range_text)):
        if not all(test(version, operator, bound) for operator, bound in comparators):
            continue
        if not version[3]:
            return True
        # a prerelease only through a comparator that names a prerelease of the same version
        if any(bound[3] and bound[:3] == version[:3] for _, bound in comparators):
            return True
    return False


def pick(versions, latest, range_text):
    """npm's choice for a range: the `latest` tag when it satisfies, else the highest version that does, else None."""
    sets = compile_range(range_text)
    if latest and satisfies(latest, range_text, sets):
        return latest
    good = [version for version in versions if satisfies(version, range_text, sets)]
    return max(good, key=lambda version: key(parse(version))) if good else None


def fits(manifest, system):
    """Whether npm installs this package on SYSTEM ({'os': 'linux', 'cpu': 'x64', 'libc': 'glibc'}): its os, cpu and libc
    fields, each a list of names or of !names."""
    for field in ('os', 'cpu', 'libc'):
        allowed = manifest.get(field)
        if not allowed:
            continue
        allowed = [allowed] if isinstance(allowed, str) else allowed
        value = system[field]
        if f'!{value}' in allowed:
            return False
        positive = [name for name in allowed if not name.startswith('!')]
        if positive and value not in positive:
            return False
    return True


def edges(manifest):
    """(name, range, optional) of what npm installs for MANIFEST: dependencies, optionalDependencies, and the peer
    dependencies peerDependenciesMeta does not mark optional (npm 7 and later install those). devDependencies are never
    installed for a package that comes from the registry."""
    found = {}
    for name, spec in (manifest.get('dependencies') or {}).items():
        found[name] = (spec, False)
    for name, spec in (manifest.get('optionalDependencies') or {}).items():
        found[name] = (spec, True)
    meta = manifest.get('peerDependenciesMeta') or {}
    for name, spec in (manifest.get('peerDependencies') or {}).items():
        if not (meta.get(name) or {}).get('optional') and name not in found:
            found[name] = (spec, False)
    return [(name, spec, optional) for name, (spec, optional) in sorted(found.items())]


def resolve(name, version, fetch, system, detail=None):
    """Every package npm would install for NAME@VERSION, as a list of manifests (the root first, then level by level), and
    the dependencies whose specification is not a registry range or names no version that exists (said, never guessed).

    FETCH(names) answers many registry questions at once: {name: the registry's abbreviated record of that name} (its
    dist-tags and every version's manifest, as npm itself reads it). It is called once per level of the tree.
    DETAIL(pairs) answers {(name, version): the full manifest}: the abbreviated record has no libc field, so an optional
    package that passes os and cpu is read whole before it is counted (a glibc build and a musl build share both)."""
    records = fetch([name])
    if version not in records[name].get('versions', {}):
        raise Unsupported(f'{name}@{version}')
    root = records[name]['versions'][version]
    chosen = {name: {version: root}}     # name -> {version: manifest}
    order, unsupported = [root], []
    level = [root]
    while level:
        wanted = []
        for manifest in level:
            for dep, spec, optional in edges(manifest):
                try:
                    wanted.append((dep, spec, compile_range(spec), optional))
                except Unsupported:
                    unsupported.append(f'{manifest["name"]} → {dep}@{spec}')
        wanted = [item for item in wanted if not any(satisfies(have, item[1], item[2]) for have in chosen.get(item[0], {}))]
        missing = sorted({item[0] for item in wanted} - set(records))
        if missing:
            records.update(fetch(missing))
        level, targets = [], []
        for dep, spec, sets, optional in wanted:
            if any(satisfies(have, spec, sets) for have in chosen.get(dep, {})):
                continue
            record = records[dep]
            latest = record.get('dist-tags', {}).get('latest')
            target = latest if latest and satisfies(latest, spec, sets) else pick(list(record.get('versions', {})), None, spec)
            if target is None:
                if not optional:
                    unsupported.append(f'{dep}@{spec}')
                continue
            found = record['versions'][target]
            if optional and not fits(found, system):
                continue
            chosen.setdefault(dep, {})[target] = found
            targets.append((dep, target, optional))
        whole = detail(sorted({(dep, target) for dep, target, optional in targets if optional})) \
            if detail and any(optional for _, _, optional in targets) else {}
        for dep, target, optional in targets:
            if (dep, target) in whole and not fits(whole[(dep, target)], system):
                del chosen[dep][target]
                continue
            order.append(chosen[dep][target])
            level.append(chosen[dep][target])
    return order, unsupported
