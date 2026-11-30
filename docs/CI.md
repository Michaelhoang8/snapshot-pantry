# Hosted checks

The workflow has four jobs: Windows temporary contracts, Linux temporary contracts, actual Linux PostgreSQL recovery, and a hosted Chromium workflow.

The two contract jobs run the current Python suite, the 12 preserved legacy tests and a clean React/TypeScript build. The native job acquires the exact image digest, executes all seven cases, retains complete artifact ZIPs, independently verifies them, and runs cancellation/worker-loss/owner-loss drills.

The browser job uses Ubuntu 24.04 and Playwright 1.58. It starts an owned loopback server, creates a real capture and restore through the UI, downloads actual native artifact ZIP/JSON files and independently checks those downloads. It also tests comparison-dialog focus restoration, source content, mobile containment and the preserved route. Video, screenshots, trace, network metadata and failure captures are uploaded. The script refuses local execution; local browser checks use the separate root CUA session.

The workflow definition is not a claim that hosted execution has already succeeded. Exact run metadata and recording links are added after publication and retrieval of actual completed artifacts. Local native and browser evidence retain their own execution scope.
