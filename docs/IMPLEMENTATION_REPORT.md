# Implementation report

Verified with Python 3.12, Django 5.2, and one Uvicorn worker on the local macOS host.

| Check | Observed result |
| --- | --- |
| Event types exercised | 15 of 15 |
| Historical feature inventory | 49 of 49, plus 8 built-in facts |
| API | Health and malformed JSON smoke checks passed over Uvicorn |
| Official Night 0 | 41 checks passed, including the explanation presence check. Zero failures. |
| Automated tests | 102 passed, zero failures |
| Django system checks | Passed with development and production settings |
| Dependency lock | Verified with uv in offline mode |
| Docker and Nginx | Configuration supplied. Docker and Nginx executables were unavailable locally. |

## Local HTTP benchmark

| Scenario | Requests | Failed | Requests/s | Mean ms | P50 ms | P95 ms | P99 ms | Max ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sequential | 30 | 0 | 547.28 | 1.827 | 1.637 | 2.456 | 3.008 | 3.008 |
| Independent sessions | 30 | 0 | 683.15 | 29.926 | 32.671 | 39.798 | 40.258 | 40.258 |
| Same account burst | 30 | 0 | 414.73 | 53.886 | 57.623 | 64.17 | 64.637 | 64.637 |
| Duplicates | 30 | 0 | 432.21 | 42.104 | 43.934 | 59.524 | 62.663 | 62.663 |
| Out of order | 30 | 0 | 412.15 | 60.901 | 60.203 | 70.84 | 71.816 | 71.816 |
| Intentional gap | 1 | 0 | 0.66 | 1506.925 | 1506.925 | 1506.925 | 1506.925 | 1506.925 |
| Rule updates | 30 | 0 | 277.31 | 3.605 | 3.157 | 5.639 | 9.086 | 9.086 |

All 181 benchmark requests succeeded. The Uvicorn process RSS after the run was 49.1 MiB. The gap scenario intentionally waited for the configured 1,500 ms timeout.

| In-process benchmark, 100 repetitions | Mean ms | P95 ms | Max ms |
| --- | ---: | ---: | ---: |
| Cold rule translation | 0.32 | 0.36 | 2.661 |
| Feature registry batch | 0.59 | 0.695 | 1.586 |

The feature batch called all historical feature calculations against 100 prior payment events. A cProfile run of the test suite concentrated the measured engine CPU in cold rule translation. Rule caching keeps translation out of the ordinary money-event path.

## Verification limits

The external model path was tested with mocked HTTP success and failure. Live provider behavior, Docker builds, public deployment, 48-hour uptime, and hidden evaluation results remain unverified. English paraphrase coverage is limited to the tested examples and compiler grammar.
