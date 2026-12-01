# Noticed while building, left unfixed

Status: needs-triage

- `tests/test_package_child.py:142`: `StartedOneWayTests` asserts that `serial` is not in `sys.modules`, but its
  `setUp` removes the module only after each test. Where pyserial is installed,
  `tests/test_cli.py:238` (`test_doctor_reports_podman_for_optional_analysis_containers`) imports it first, so the
  first test of the class fails in a whole run and passes alone. Checked on 2026-11-30 with the code of `0fd81e0`:
  the two tests fail together there too. CI installs no hardware extras, so it does not see this.
