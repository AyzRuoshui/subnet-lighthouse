# Demo artifacts

| File | What it is |
| --- | --- |
| `finney-2026-12-06.html` | Full report from scanning all 23 services published on Finney at block 9,663,961 |
| `finney-2026-12-06.json.gz` | The gzipped snapshot behind that report (1,801 operations) |
| `finney-2026-12-06.md` | Markdown summary |
| `mock-fleet.html` | Offline report over the eight deterministic mock services |
| `report-screenshot.png` | Screenshot used in the README |
| `demo.mp4` | 87-second walkthrough: scan, report, failure modes, CI gate |

Regenerate the live report with:

```bash
subnet-lighthouse scan --network finney --samples 2 --out report/
```

Regenerate the mock report with:

```bash
python examples/mock_fleet.py &
subnet-lighthouse scan --registry examples/mock-registry.json --allow-local --out report/
```
