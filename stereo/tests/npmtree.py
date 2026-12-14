#!/usr/bin/python3
"""npmtree.py: npm's ranges (node-semver) and npm's choice of versions, read from the registry's records before npm runs.

No network: the registry is a dict of abbreviated records. The range cases are node-semver's documented ones
(README, "Advanced Range Syntax" and "Prerelease Tags"); the red cases are the same ranges with a version just outside."""
from pathlib import Path
import sys
import unittest

SOURCE = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
import npmtree

LINUX = dict(os='linux', cpu='x64', libc='glibc')


class Ranges(unittest.TestCase):
    def test_the_documented_ranges(self):
        cases = [
            ('1.2.3', '^1.2.0', True), ('2.0.0', '^1.2.0', False), ('0.2.5', '^0.2.3', True), ('0.3.0', '^0.2.3', False),
            ('0.0.3', '^0.0.3', True), ('0.0.4', '^0.0.3', False), ('1.9.9', '^1.x', True), ('0.9.0', '^0.x', True),
            ('0.1.0', '^0.0.x', False), ('0.0.9', '^0.0', True),
            ('1.2.9', '~1.2.3', True), ('1.3.0', '~1.2.3', False), ('1.9.0', '~1', True), ('2.0.0', '~1', False),
            ('1.2.3', '1.2.3 - 2.3.4', True), ('2.3.5', '1.2.3 - 2.3.4', False), ('2.3.9', '1.2.3 - 2.3', True),
            ('2.4.0', '1.2.3 - 2.3', False), ('1.2.0', '1.2 - 2', True), ('3.0.0', '1.2 - 2', False),
            ('1.5.0', '1.x', True), ('2.0.0', '1.x', False), ('3.0.0', '*', True), ('3.0.0', '', True),
            ('1.2.3', '>1.2', False), ('1.3.0', '>1.2', True), ('1.2.9', '<=1.2', True), ('1.3.0', '<=1.2', False),
            ('1.1.9', '<1.2', True), ('1.2.0', '<1.2', False), ('1.2.0', '>= 1.2.0 < 1.3.0', True),
            ('1.0.0', '1.0.0', True), ('1.0.1', '=1.0.0', False), ('2.0.0', '1.x || >=2.5.0', False),
            ('2.5.0', '1.x || >=2.5.0', True),
            # DeepSeek Harness's own requirement against Debian testing's and sid's Node.js on 2026-12-14
            ('24.22.2', '^24.22.3 || >=26.13.1', False), ('24.24.0', '^24.22.3 || >=26.13.1', True),
            ('26.0.0', '^24.22.3 || >=26.13.1', False), ('26.13.1', '^24.22.3 || >=26.13.1', True),
        ]
        for version, spec, expected in cases:
            self.assertEqual(npmtree.satisfies(version, spec), expected, (version, spec))

    def test_prereleases_only_through_their_own_version(self):
        self.assertTrue(npmtree.satisfies('1.2.3-alpha.7', '>1.2.3-alpha.3'))
        self.assertFalse(npmtree.satisfies('3.4.5-alpha.9', '>1.2.3-alpha.3'))
        self.assertTrue(npmtree.satisfies('1.2.3-beta.1', '^1.2.3-beta.0'))
        self.assertFalse(npmtree.satisfies('1.2.4-beta.1', '^1.2.3-beta.0'))
        self.assertFalse(npmtree.satisfies('3.0.0-alpha', '*'))
        self.assertTrue(npmtree.satisfies('1.2.3-rc.2', '1.2.3-rc.2'))

    def test_specifications_that_are_not_ranges_are_named(self):
        for spec in ('npm:other@1', 'git+https://example.org/x.git', 'github:a/b', 'file:../x', 'a/b#main', 'https://x/y.tgz'):
            with self.assertRaises(npmtree.Unsupported):
                npmtree.compile_range(spec)

    def test_pick_prefers_latest_then_the_highest(self):
        self.assertEqual(npmtree.pick(['1.0.0', '1.1.0', '2.0.0'], '2.0.0', '^1.0.0'), '1.1.0')
        self.assertEqual(npmtree.pick(['1.0.0', '1.1.0', '1.2.0'], '1.1.0', '^1.0.0'), '1.1.0')
        self.assertIsNone(npmtree.pick(['1.0.0'], '1.0.0', '^2'))

    def test_os_cpu_and_libc(self):
        self.assertTrue(npmtree.fits({'os': ['linux'], 'cpu': ['x64']}, LINUX))
        self.assertFalse(npmtree.fits({'os': ['darwin']}, LINUX))
        self.assertFalse(npmtree.fits({'os': ['!linux']}, LINUX))
        self.assertFalse(npmtree.fits({'cpu': ['arm64']}, LINUX))
        self.assertFalse(npmtree.fits({'libc': ['musl']}, LINUX))
        self.assertTrue(npmtree.fits({}, LINUX))


def record(name, versions, latest=None):
    return {'name': name, 'dist-tags': {'latest': latest or versions[-1][0]},
            'versions': {version: dict(name=name, version=version, dist=dict(tarball=f'https://registry.npmjs.org/{name}/-/x-{version}.tgz'),
                                       **fields) for version, fields in versions}}


class Tree(unittest.TestCase):
    REGISTRY = {
        'tool': record('tool', [('1.0.0', dict(dependencies={'a': '^1.0.0', 'b': '~2.1.0'},
                                               optionalDependencies={'mac-only': '1.0.0', 'linux-x64': '1.0.0', 'linux-musl': '1.0.0'},
                                               peerDependencies={'p': '^3', 'q': '^1'}, peerDependenciesMeta={'q': {'optional': True}}))]),
        'a': record('a', [('1.0.0', {}), ('1.4.0', dict(dependencies={'b': '^2.0.0'})), ('2.0.0', {})], latest='2.0.0'),
        'b': record('b', [('2.0.5', {}), ('2.1.3', {}), ('2.2.0', {})]),
        'mac-only': record('mac-only', [('1.0.0', dict(os=['darwin']))]),
        'linux-x64': record('linux-x64', [('1.0.0', dict(os=['linux'], cpu=['x64']))]),
        'linux-musl': record('linux-musl', [('1.0.0', dict(os=['linux'], cpu=['x64']))]),
        'p': record('p', [('3.1.0', {})]),
        'q': record('q', [('1.0.0', {})]),
    }

    def fetch(self, names):
        self.asked.append(sorted(names))
        return {name: self.REGISTRY[name] for name in names}

    def detail(self, pairs):
        # the full manifest of musl's build names its libc, which the abbreviated record leaves out
        return {(name, version): dict(self.REGISTRY[name]['versions'][version], **({'libc': ['musl']} if name == 'linux-musl' else {}))
                for name, version in pairs}

    def test_the_packages_npm_would_place(self):
        self.asked = []
        order, unsupported = npmtree.resolve('tool', '1.0.0', self.fetch, LINUX, self.detail)
        found = sorted(f'{m["name"]}@{m["version"]}' for m in order)
        # a: latest 2.0.0 is outside ^1.0.0, so the highest inside (1.4.0); b: ~2.1.0 gives 2.1.3, which also serves
        # a's ^2.0.0; the mac and the musl build are left out; the required peer is in, the optional peer is not
        self.assertEqual(found, ['a@1.4.0', 'b@2.1.3', 'linux-x64@1.0.0', 'p@3.1.0', 'tool@1.0.0'])
        self.assertEqual(unsupported, [])
        self.assertEqual(order[0]['name'], 'tool')
        self.assertEqual(len(self.asked), 2)    # one question per level of the tree, every name read once

    def test_a_dependency_that_is_not_a_range_is_said(self):
        registry = dict(self.REGISTRY, tool=record('tool', [('1.0.0', dict(dependencies={'a': '^1.0.0', 'g': 'github:o/g'}))]))
        order, unsupported = npmtree.resolve('tool', '1.0.0', lambda names: {n: registry[n] for n in names}, LINUX)
        self.assertEqual(unsupported, ['tool → g@github:o/g'])
        self.assertIn('a', [m['name'] for m in order])

    def test_a_version_that_does_not_exist(self):
        with self.assertRaises(npmtree.Unsupported):
            npmtree.resolve('tool', '9.9.9', lambda names: {n: self.REGISTRY[n] for n in names}, LINUX)


if __name__ == '__main__':
    unittest.main()
