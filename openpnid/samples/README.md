# Sample drawings: the DEXPI reference P&ID

The example drawings that come with OpenPnID are the official DEXPI reference
P&ID, in two formats, copied unchanged:

| File | What it is | Source |
|---|---|---|
| `reference_pid.xml`, `reference_pid.svg` | DEXPI 2.0.1 reference P&ID, DEXPI XML and its SVG rendering | DEXPI 2.0.1 specification supporting materials, <https://dexpi.org/specifications/> |
| `C01V04-VER.EX01.xml`, `C01V04-VER.EX01.svg` | Reference P&ID C01 (DEXPI 1.3), Proteus XML and its SVG rendering | DEXPI e.V. TrainingTestCases, <https://gitlab.com/dexpi/TrainingTestCases>, folder `dexpi 1.3/example pids/C01 DEXPI Reference P&ID` |

Both are © DEXPI e.V., licensed under **Creative Commons Attribution 4.0
International (CC BY 4.0)**, <https://creativecommons.org/licenses/by/4.0/>.
They are not covered by this repository's AGPL-3.0 licence.

They are the editor's sample drawings, the isolation module's default drawing,
and what the tests run on straight after a clone. The other example drawings of
TrainingTestCases are optional: put a copy of that repository at
`data/TrainingTestCases-master/` and the tests that use them run instead of
being skipped.
