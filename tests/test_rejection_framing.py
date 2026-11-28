"""Complete error-response behavior through public runtime and worker seams."""
import json
from pathlib import Path
import tempfile
import unittest


def line_model(max_lines=2):
    def step(command, capture, lines):
        return {"op": "exchange", "tx": [{"text": command + "\n"}],
                "rx": {"mode": "lines", "max_bytes": 128,
                       "end": {"line_equals": "END"}, "max_lines": lines},
                "timeout_ms": 1000, "capture": capture,
                "expect": {"final_line_equals": "END", "reject_line_prefix": ["ERR:"]}}
    identify = step("WHO", "identity", 4)
    identify["expect"]["contains_line"] = "DEVICE=LAB"
    apply = step("APPLY", "reply", max_lines)
    apply["expect"]["first_line_prefix"] = "END"
    return {"schema": "interface-model/7", "device": {"name": "Scripted controller"},
            "channel": {"type": "tcp"}, "identity": {"operation": "identify"},
            "operations": {
                "identify": {"effect": "read", "parameters": {},
                             "outputs": {"identity": {"from": "identity", "kind": "utf8", "strip": True}},
                             "steps": [identify]},
                "apply": {"effect": "write", "parameters": {}, "outputs": {},
                          "steps": [apply]}},
            "provenance": [{"item": "operations." + name, "source": "independent toy protocol fixture"}
                           for name in ("identify", "apply")]}


def predicted_replies():
    return {"schema": "interface-replies/1", "operations": {
        "identify": {"steps": [["DEVICE=LAB", "END"]]},
        "apply": {"steps": [["END"]]}}}


class CompleteRejectionTests(unittest.TestCase):
    def test_pilot01_B8_a_one_line_bound_with_a_reject_prefix_qualifies_with_its_error_case(self):
        # `max_lines` is the most lines the firmware sends in one reply. The 2026-10-27 rule refused 1 here.
        from generative_driver.toolkit import call_tool
        for lines in (2, 1):
            with self.subTest(max_lines=lines), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "model.json").write_text(json.dumps(line_model(max_lines=lines)))
                (root / "replies.json").write_text(json.dumps(predicted_replies()))
                result = call_tool("model_qualify", {"run_dir": str(root / "run"), "model_dir": str(root),
                                                     "replies": str(root / "replies.json")})
                self.assertTrue(result["ok"], result)
                report = json.loads(Path(result["report"]).read_text())
                errors = [case for variant in report["operations"]["apply"]["variants"].values()
                          for case in variant["negatives"] if case["fault"] == "error"]
                self.assertTrue(errors and all(case["negative_pass"] for case in errors), errors)

    def test_pilot01_B9_the_model_check_accepts_a_one_line_bound_for_every_completion_form(self):
        from generative_driver.toolkit import call_tool
        for end in ({"line_equals": "END"}, {"line_token": "END"}, {"line_prefix": "END"}):
            with self.subTest(end=end), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                candidate = line_model(max_lines=1)
                candidate["operations"]["apply"]["steps"][0]["rx"]["end"] = end
                (root / "model.json").write_text(json.dumps(candidate))
                checked = call_tool("model_validate", {"model_dir": str(root), "run_dir": str(root / "run")})
                self.assertTrue(checked["ok"], checked)

    def test_a_rejection_that_is_its_own_completion_can_use_one_line(self):
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = line_model(max_lines=1)
            step = candidate["operations"]["apply"]["steps"][0]
            step["rx"]["end"] = {"line_token": "RESULT"}
            step["expect"] = {"final_line_equals": "RESULT OK", "reject_line_prefix": ["RESULT ERR:"]}
            replies = predicted_replies()
            replies["operations"]["apply"]["steps"] = [["RESULT OK"]]
            (root / "model.json").write_text(json.dumps(candidate))
            (root / "replies.json").write_text(json.dumps(replies))
            result = call_tool("model_qualify", {"run_dir": str(root / "run"),
                "model_dir": str(root), "replies": str(root / "replies.json")})
            self.assertTrue(result["ok"], result)

    def test_multiline_rejection_is_captured_completely_without_retry_or_later_steps(self):
        from interface_runtime.engine import execute
        from line_device import line_device
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                candidate = line_model(max_lines=3)
                candidate["operations"]["apply"]["steps"].append(
                    {**candidate["operations"]["apply"]["steps"][0],
                     "tx": [{"text": "VERIFY\n"}], "capture": "verified"})
                rejection = newline.join((b"ERR:denied", b"DETAIL:state not ready", b"END")) + newline
                seen = []
                with line_device({b"WHO": newline.join((b"DEVICE=LAB", b"END")) + newline,
                                  b"APPLY": rejection, b"VERIFY": b"END\n"}, seen) as binding:
                    result = execute(candidate, "apply", binding=binding, allow_effects=["write"])
                self.assertFalse(result["ok"])
                self.assertEqual(result["outputs"], {})
                self.assertEqual(result["error"]["fault"], "model")
                self.assertEqual(result["error"]["code"], "execution_error")
                self.assertEqual(result["transcript"][-1]["rx_hex"], rejection.hex())
                self.assertEqual(result["transcript"][-1]["status"], "completed")
                self.assertTrue(result["transcript"][-1]["device_rejected"])
                self.assertEqual(seen, [b"WHO", b"APPLY"])

    def test_pilot01_B7_a_rejection_ends_the_reply_at_the_line_bound_and_other_lines_beyond_it_are_a_limit(self):
        from interface_runtime.engine import execute
        from line_device import line_device
        rejected = "execution_error"
        for reply, read, code in ((b"ERR:denied\nDETAIL:extra\nEND\n", b"ERR:denied\nDETAIL:extra\n", rejected),
                                  (b"NOTE:first\nERR:denied\n", b"NOTE:first\nERR:denied\n", rejected),
                                  (b"NOTE:first\nNOTE:second\nEND\n", None, "limit")):
            with self.subTest(reply=reply):
                candidate = line_model(max_lines=2)
                candidate["operations"]["apply"]["steps"][0]["timeout_ms"] = 100
                seen = []
                with line_device({b"WHO": b"DEVICE=LAB\nEND\n", b"APPLY": reply}, seen) as binding:
                    result = execute(candidate, "apply", binding=binding, allow_effects=["write"])
                self.assertFalse(result["ok"])
                self.assertEqual((result["outputs"], result["error"]["code"]), ({}, code))
                entry = result["transcript"][-1]
                if read is None:
                    self.assertEqual((entry["status"], entry.get("device_rejected")), ("attempted", None))
                else:
                    self.assertEqual((entry["status"], entry.get("device_rejected"), entry["rx_hex"]),
                                     ("completed", True, read.hex()))
                self.assertEqual(seen, [b"WHO", b"APPLY"])    # Never retried.

    def test_qualification_uses_a_minimal_error_reply_within_the_declared_byte_bound(self):
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = line_model(max_lines=2)
            candidate["operations"]["apply"]["steps"][0]["rx"]["max_bytes"] = 12
            (root / "model.json").write_text(json.dumps(candidate))
            (root / "replies.json").write_text(json.dumps(predicted_replies()))
            result = call_tool("model_qualify", {"run_dir": str(root / "run"),
                "model_dir": str(root), "replies": str(root / "replies.json")})
            self.assertTrue(result["ok"], result)

    def test_pilot01_B18_qualification_sends_the_rejection_alone_where_two_lines_exceed_the_byte_bound(self):
        # `ERR:` and `END` on two lines need 9 bytes and the step reads 8. The rejection line alone fits, and it is a
        # reply the driver reads.
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = line_model(max_lines=2)
            candidate["operations"]["apply"]["steps"][0]["rx"]["max_bytes"] = 8
            (root / "model.json").write_text(json.dumps(candidate))
            (root / "replies.json").write_text(json.dumps(predicted_replies()))
            result = call_tool("model_qualify", {"run_dir": str(root / "run"),
                "model_dir": str(root), "replies": str(root / "replies.json")})
            self.assertTrue(result["ok"], result)
            report = json.loads(Path(result["report"]).read_text())
            errors = [case for variant in report["operations"]["apply"]["variants"].values()
                      for case in variant["negatives"] if case["fault"] == "error"]
            self.assertTrue(errors and all(case["negative_pass"] for case in errors), errors)

    def test_qualification_completes_a_whitespace_prefixed_single_line_error(self):
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = line_model(max_lines=1)
            step = candidate["operations"]["apply"]["steps"][0]
            step["rx"]["end"] = {"line_token": "RESULT"}
            step["expect"] = {"final_line_equals": "RESULT OK", "reject_line_prefix": ["  "]}
            replies = predicted_replies();replies["operations"]["apply"]["steps"] = [["RESULT OK"]]
            (root / "model.json").write_text(json.dumps(candidate))
            (root / "replies.json").write_text(json.dumps(replies))
            result = call_tool("model_qualify", {"run_dir": str(root / "run"),
                "model_dir": str(root), "replies": str(root / "replies.json")})
            self.assertTrue(result["ok"], result)

    def test_qualifier_reports_delay_only_operations_without_a_transfer_crash(self):
        from generative_driver.toolkit import call_tool
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = line_model()
            candidate["operations"]["apply"]["steps"] = [{"op": "delay", "ms": 1}]
            replies = predicted_replies();replies["operations"]["apply"]["steps"] = []
            (root / "model.json").write_text(json.dumps(candidate))
            (root / "replies.json").write_text(json.dumps(replies))
            result = call_tool("model_qualify", {"run_dir": str(root / "run"),
                "model_dir": str(root), "replies": str(root / "replies.json")})
            self.assertFalse(result["ok"])
            self.assertIn("apply", result.get("not_qualified", []), result)
            self.assertTrue(Path(result["report"]).is_file())


class ReceivedBytesTests(unittest.TestCase):
    """A timed-out exchange keeps what it received, so a rejection line that arrived without its completion line is
    visible to the caller and to a repair."""

    def apply(self, reply):
        from interface_runtime.engine import execute
        from line_device import line_device
        candidate = line_model(max_lines=2)
        candidate["operations"]["apply"]["steps"][0]["timeout_ms"] = 100
        replies = {b"WHO": b"DEVICE=LAB\nEND\n"}
        if reply is not None:
            replies[b"APPLY"] = reply
        with line_device(replies) as binding:
            return execute(candidate, "apply", binding=binding, allow_effects=["write"])

    def test_pilot01_B1_a_timed_out_exchange_keeps_the_bytes_it_received(self):
        for reply in (b"EN", b"NOTE:first\nEN"):
            with self.subTest(reply=reply):
                result = self.apply(reply)
                self.assertEqual(result["error"]["code"], "timeout")
                self.assertEqual(result["transcript"][-1]["status"], "attempted")
                self.assertEqual(result["transcript"][-1]["rx_hex"], reply.hex())

    def test_pilot01_B2_silence_records_no_bytes(self):
        result = self.apply(None)
        self.assertEqual(result["error"]["code"], "timeout")
        self.assertEqual(result["transcript"][-1]["status"], "attempted")
        self.assertEqual(result["transcript"][-1]["rx_hex"], "")

    def test_pilot01_B3_a_rejection_line_without_its_completion_line_is_a_device_rejection(self):
        # The firmware answers a refused command with one line in place of its completion line. The reply bound allows
        # two lines, so the read waits out the deadline for a second one, and then reports what the device said.
        result = self.apply(b"ERR:denied\n")
        entry = result["transcript"][-1]
        self.assertEqual((result["error"]["code"], result["error"]["message"]),
                         ("execution_error", "response expectation mismatch"))
        self.assertEqual((entry["status"], entry.get("device_rejected"), entry["rx_hex"]),
                         ("completed", True, b"ERR:denied\n".hex()))

    def test_pilot01_B5_a_one_line_reply_bound_returns_a_rejection_at_once(self):
        import time
        from interface_runtime.engine import execute
        from line_device import line_device
        candidate = line_model(max_lines=1)
        candidate["operations"]["apply"]["steps"][0]["timeout_ms"] = 5000
        with line_device({b"WHO": b"DEVICE=LAB\nEND\n", b"APPLY": b"ERR:denied\n"}) as binding:
            started = time.monotonic()
            result = execute(candidate, "apply", binding=binding, allow_effects=["write"])
            elapsed = time.monotonic() - started
        entry = result["transcript"][-1]
        self.assertEqual(result["error"]["code"], "execution_error")
        self.assertEqual((entry["status"], entry.get("device_rejected"), entry["rx_hex"]),
                         ("completed", True, b"ERR:denied\n".hex()))
        self.assertLess(elapsed, 2.5, "a one-line reply must not wait out the deadline")

    def test_pilot01_B6_a_rejection_followed_by_its_completion_line_is_read_whole_and_the_next_call_is_clean(self):
        from interface_runtime.engine import Session
        from line_device import line_device
        seen = []
        with line_device({b"WHO": b"DEVICE=LAB\nEND\n", b"APPLY": b"ERR:denied\nEND\n"}, seen) as binding:
            with Session(line_model(max_lines=2), binding=binding, allow_effects=["write"]) as session:
                rejected, after = session.execute("apply"), session.execute("identify")
        entry = rejected["transcript"][-1]
        self.assertEqual((entry["status"], entry.get("device_rejected"), entry["rx_hex"]),
                         ("completed", True, b"ERR:denied\nEND\n".hex()))
        self.assertTrue(after["ok"], after)
        self.assertEqual(seen, [b"WHO", b"APPLY", b"WHO"])

    def test_pilot01_B11_a_recorded_rejection_line_replays_as_the_same_rejection(self):
        from interface_runtime import transports
        from interface_runtime.engine import execute
        from interface_runtime.evidence import RecordingFactory, ReplayFactory
        from line_device import line_device
        candidate = line_model(max_lines=1)
        recorder = RecordingFactory(transports.open_transport)
        with line_device({b"WHO": b"DEVICE=LAB\nEND\n", b"APPLY": b"ERR:denied\n"}) as binding:
            live = execute(candidate, "apply", binding=binding, allow_effects=["write"], transport_factory=recorder)
        fixture = {"schema": "interface-replay/1", "transactions": recorder.transactions}
        replayed = execute(candidate, "apply", allow_effects=["write"], transport_factory=ReplayFactory(fixture))
        for result in (live, replayed):
            entry = result["transcript"][-1]
            self.assertEqual((result["error"]["code"], entry["status"], entry.get("device_rejected"), entry["rx_hex"]),
                             ("execution_error", "completed", True, b"ERR:denied\n".hex()))

    def test_pilot01_B12_bytes_that_arrive_as_the_deadline_passes_are_kept(self):
        # The read returns its bytes and the clock is then past the deadline: the bytes still count.
        from types import SimpleNamespace
        from unittest.mock import patch
        from interface_runtime import transports
        clock = [0.0]

        class Port:
            def __init__(self, reply):
                self.reply = reply
            in_waiting = property(lambda self: len(self.reply))
            def write(self, data):
                return len(data)
            def read(self, size):
                clock[0] = 10.0
                data, self.reply = self.reply[:size], self.reply[size:]
                return data
            def close(self):
                pass

        rx = line_model(max_lines=1)["operations"]["apply"]["steps"][0]["rx"]
        with patch.object(transports, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            stream = transports._Stream(Port(b"ERR:denied\n"), "uart")
            self.assertEqual(stream.exchange(b"APPLY\n", rx, 1000, rejects=("ERR:",)), b"ERR:denied\n")
            clock[0] = 0.0
            stream = transports._Stream(Port(b"EN"), "uart")
            with self.assertRaises(transports.TransportError) as failed:
                stream.exchange(b"APPLY\n", rx, 1000, rejects=("ERR:",))
        self.assertEqual((failed.exception.code, failed.exception.received), ("timeout", b"EN"))

    def test_pilot01_B13_a_success_reply_that_arrives_as_the_deadline_passes_is_still_late(self):
        # Only a rejection is taken past the deadline. A completion line that lands late is a timeout, with its bytes.
        from types import SimpleNamespace
        from unittest.mock import patch
        from interface_runtime import transports
        clock = [0.0]

        class Port:
            reply = b"END\n"
            in_waiting = property(lambda self: len(self.reply))
            def write(self, data):
                return len(data)
            def read(self, size):
                clock[0] = 10.0
                data, self.reply = self.reply[:size], self.reply[size:]
                return data
            def close(self):
                pass

        rx = line_model()["operations"]["apply"]["steps"][0]["rx"]
        with patch.object(transports, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            with self.assertRaises(transports.TransportError) as failed:
                transports._Stream(Port(), "uart").exchange(b"APPLY\n", rx, 1000, rejects=("ERR:",))
        self.assertEqual((failed.exception.code, failed.exception.received), ("timeout", b"END\n"))

    def test_qualification_runs_a_model_whose_channel_resets_when_opened_or_waits_for_a_boot_line(self):
        # Qualification scripts the device: nothing is reset, so no reset grant is needed, and the script prints the
        # boot line the model declares.
        from generative_driver.toolkit import call_tool
        for channel in ({"resets_on_open": True}, {"boot": {"line_prefix": "READY", "timeout_ms": 3000}}):
            with self.subTest(channel=channel), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                candidate = line_model()
                candidate["channel"] = {"type": "uart", "baudrate": 115200, **channel}
                (root / "model.json").write_text(json.dumps(candidate))
                (root / "replies.json").write_text(json.dumps(predicted_replies()))
                result = call_tool("model_qualify", {"run_dir": str(root / "run"), "model_dir": str(root),
                                                     "replies": str(root / "replies.json")})
                self.assertTrue(result["ok"], result)

    def test_pilot01_B14_a_usb_reply_that_arrives_as_the_deadline_passes_is_kept_with_the_timeout(self):
        # Behaviour 4 holds on every transport: a timed-out exchange records the bytes it received.
        from types import SimpleNamespace
        from unittest.mock import patch
        from interface_runtime import transports
        from interface_runtime.engine import execute
        clock = [0.0]

        class Device:
            def write(self, endpoint, data, timeout=None):
                return len(data)
            def read(self, endpoint, size, timeout=None):
                clock[0] += 10.0
                return b"OK"
            def ctrl_transfer(self, request_type, request, value, index, data_or_length, timeout=None):
                clock[0] += 10.0
                return b"OK"

        channel = {"type": "usb", "in_endpoint": 0x81, "out_endpoint": 0x02}
        with patch.object(transports, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            with self.assertRaises(transports.TransportError) as bulk:
                transports._USB._scripted(Device(), channel).exchange(b"Q", {"mode": "exact", "length": 2}, 100)
            setup = {"request_type": 0xC0, "request": 1, "value": 0, "index": 0}
            with self.assertRaises(transports.TransportError) as control:
                transports._USB._scripted(Device(), channel).control(setup, b"", {"mode": "up_to", "max_bytes": 8}, 100)
        for failed in (bulk, control):
            self.assertEqual((failed.exception.code, failed.exception.received), ("timeout", b"OK"))
        # The engine keeps a timed-out control request's bytes in its transcript, as it does an exchange's.
        model = {"schema": "interface-model/7", "device": {"name": "Scripted USB"}, "channel": channel,
                 "identity": {"operation": "identify"},
                 "operations": {"identify": {"effect": "read", "parameters": {},
                                             "outputs": {"identity": {"from": "reply", "kind": "hex"}},
                                             "steps": [{"op": "usb_control", "setup": setup, "tx": [],
                                                        "rx": {"mode": "up_to", "max_bytes": 8}, "timeout_ms": 100,
                                                        "capture": "reply", "expect": {"prefix_hex": "4f"}}]}},
                 "provenance": [{"item": "operations.identify", "source": "independent toy protocol fixture"}]}
        clock[0] = 0.0
        with patch.object(transports, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            scripted = lambda *_: transports._USB._scripted(Device(), channel)
            result = execute(model, "identify", transport_factory=scripted)
        self.assertEqual((result["error"]["code"], result["transcript"][-1]["rx_hex"]), ("timeout", b"OK".hex()))

    def test_pilot01_B15_a_rejection_that_fills_the_byte_bound_is_the_reply(self):
        # Two lines are allowed, but the rejection line fills `max_bytes`: nothing can follow it. Another line that
        # fills the bound is still a reply that does not fit.
        from interface_runtime.engine import execute
        from line_device import line_device
        for reply, code, status in ((b"ERR:denied\n", "execution_error", "completed"),
                                    (b"NOTE:first\n", "limit", "attempted")):
            with self.subTest(reply=reply):
                candidate = line_model(max_lines=2)
                candidate["operations"]["apply"]["steps"][0]["rx"]["max_bytes"] = len(reply)
                with line_device({b"WHO": b"DEVICE=LAB\nEND\n", b"APPLY": reply}) as binding:
                    result = execute(candidate, "apply", binding=binding, allow_effects=["write"])
                entry = result["transcript"][-1]
                self.assertEqual((result["error"]["code"], entry["status"]), (code, status), result)
                if status == "completed":
                    self.assertEqual((entry.get("device_rejected"), entry["rx_hex"]), (True, reply.hex()))

    def test_pilot01_B16_a_transport_that_fails_to_close_still_reports_the_timeout_and_its_bytes(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from interface_runtime import transports
        clock = [0.0]

        class Port:
            reply = b"EN"
            in_waiting = property(lambda self: len(self.reply))
            def write(self, data):
                return len(data)
            def read(self, size):
                clock[0] = 10.0
                data, self.reply = self.reply[:size], self.reply[size:]
                return data
            def close(self):
                raise OSError("port vanished")

        rx = line_model()["operations"]["apply"]["steps"][0]["rx"]
        with patch.object(transports, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            stream = transports._Stream(Port(), "uart")
            with self.assertRaises(transports.TransportError) as failed:
                stream.exchange(b"APPLY\n", rx, 1000, rejects=("ERR:",))
        self.assertEqual((failed.exception.code, failed.exception.received), ("timeout", b"EN"))
        self.assertIn("port vanished", " ".join(failed.exception.__notes__))
        self.assertTrue(stream.closed)

    def test_pilot01_B17_a_usb_frame_that_completes_as_the_deadline_passes_is_kept_with_the_timeout(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from interface_runtime import transports
        clock = [0.0]

        class Device:
            def write(self, endpoint, data, timeout=None):
                return len(data)
            def read(self, endpoint, size, timeout=None):
                clock[0] += 10.0
                return b"\xaa\x01\x00"

        frame = {"mode": "frame", "sync_hex": "aa", "length": {"offset": 2, "size": 1, "byteorder": "big", "add": 3},
                 "max_bytes": 16, "max_reads": 4}
        usb = transports._USB._scripted(Device(), {"type": "usb", "in_endpoint": 0x81, "out_endpoint": 0x02})
        usb.packet_size[0x81] = 8
        with patch.object(transports, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            with self.assertRaises(transports.TransportError) as failed:
                usb.exchange(b"Q", frame, 100)
        self.assertEqual((failed.exception.code, failed.exception.received), ("timeout", b"\xaa\x01\x00"))

    def test_pilot01_B4_a_one_line_rejection_completes_on_the_token_it_shares_with_success(self):
        import time
        from interface_runtime.engine import execute
        from line_device import line_device
        candidate = line_model(max_lines=1)
        step = candidate["operations"]["apply"]["steps"][0]
        step["rx"]["end"] = {"line_token": "APPLY"}
        step["expect"] = {"final_line_equals": "APPLY DONE", "reject_line_prefix": ["APPLY FAIL"]}
        step["timeout_ms"] = 5000
        with line_device({b"WHO": b"DEVICE=LAB\nEND\n", b"APPLY": b"APPLY FAIL\n"}) as binding:
            started = time.monotonic()
            result = execute(candidate, "apply", binding=binding, allow_effects=["write"])
            elapsed = time.monotonic() - started
        self.assertEqual(result["error"]["code"], "execution_error")
        self.assertEqual(result["transcript"][-1]["status"], "completed")
        self.assertTrue(result["transcript"][-1]["device_rejected"])
        self.assertEqual(result["transcript"][-1]["rx_hex"], b"APPLY FAIL\n".hex())
        self.assertLess(elapsed, 2.5, "a complete rejection must not wait out the deadline")
