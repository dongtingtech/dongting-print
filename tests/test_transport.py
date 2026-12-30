import errno
import struct
import unittest
from unittest.mock import patch

import usb.core

from dongting import printer, transport


def http_response(body, status="200 OK"):
    head = f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n\r\n".encode()
    return head + body


class FakeDevice:
    """Minimal PyUSB device double: accepts writes and serves HTTP responses."""

    def __init__(self, response=b"", write_error=None, read_error=None, ipp=False):
        self.response = response
        self.write_error = write_error
        self.read_error = read_error
        self.ipp = ipp
        self.writes = []
        self.buffer = b""

    def write(self, endpoint, data, timeout=None):
        if self.write_error:
            raise self.write_error
        data = bytes(data)
        self.writes.append(data)
        if self.ipp:
            body = b"".join(self.writes).split(b"\r\n\r\n", 1)[1]
            rid = int.from_bytes(body[4:8], "big")
            raw = struct.pack("!HHI", 0x0200, 0, rid) + b"\x03"
            self.buffer += http_response(raw)
        else:
            self.buffer += self.response
        return len(data)

    def read(self, endpoint, size, timeout=None):
        if self.read_error:
            raise self.read_error
        chunk, self.buffer = self.buffer[:size], self.buffer[size:]
        return chunk


class FakeBackend:
    def __init__(self, device=None, find_error=None):
        self.device = device
        self.find_error = find_error


class TransportHarness:
    def setUp(self):
        self.saved = (
            transport._backend,
            transport._generation,
            transport._stale,
            transport.RECONNECT_DELAYS,
        )
        transport._backend = None
        transport._generation = 0
        transport._stale = False
        transport.RECONNECT_DELAYS = (0, 0, 0)
        self.backends = []
        self.created = []
        self.disposed = []

        def new_backend():
            if not self.backends:
                self.fail("unexpected libusb context rebuild")
            backend = self.backends.pop(0)
            self.created.append(backend)
            return backend

        def find(backend, idVendor, idProduct):
            self.assertEqual(
                (idVendor, idProduct), (transport.VENDOR, transport.PRODUCT)
            )
            if backend.find_error:
                raise backend.find_error
            return backend.device

        for patcher in (
            patch.object(transport, "_new_backend", side_effect=new_backend),
            patch.object(transport.usb.core, "find", side_effect=find),
            patch.object(
                transport.usb.util,
                "dispose_resources",
                side_effect=self.disposed.append,
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.restore_state)

    def restore_state(self):
        (
            transport._backend,
            transport._generation,
            transport._stale,
            transport.RECONNECT_DELAYS,
        ) = self.saved

    def device(self, response=b"", **kwargs):
        return FakeDevice(response=response, **kwargs)


class TransportTest(TransportHarness, unittest.TestCase):
    def test_replay_safe_request_reconnects_after_gone_device(self):
        stale = self.device(
            write_error=usb.core.USBError("No such device", errno=errno.ENODEV)
        )
        fresh = self.device(http_response(b"ok"))
        self.backends = [FakeBackend(stale), FakeBackend(fresh)]
        channel = transport.Channel(11, 1)
        with self.assertLogs("dongting.transport", level="WARNING") as logs:
            status, _, data = channel.request("GET", "/state", retry=True)
        self.assertEqual((status, data), (200, b"ok"))
        self.assertIn("re-established", logs.output[0])
        self.assertEqual(len(self.created), 2)
        self.assertEqual(stale.writes, [])
        self.assertEqual(len(fresh.writes), 1)
        self.assertIn(b"GET /state HTTP/1.1", fresh.writes[0])
        self.assertEqual(self.disposed, [stale, fresh])
        self.assertFalse(transport._stale)

    def test_reconnect_finds_device_that_was_missing(self):
        fresh = self.device(http_response(b"ok"))
        self.backends = [FakeBackend(None), FakeBackend(fresh)]
        channel = transport.Channel(11, 1)
        with self.assertLogs("dongting.transport", level="WARNING"):
            status, _, data = channel.request("GET", "/state", retry=True)
        self.assertEqual((status, data), (200, b"ok"))
        self.assertEqual(len(self.created), 2)
        self.assertEqual(self.disposed, [fresh])

    def test_reconnect_attempts_are_bounded_and_next_call_recovers(self):
        self.backends = [FakeBackend(None) for _ in range(4)]
        channel = transport.Channel(11, 1)
        with self.assertRaises(ConnectionError):
            channel.request("GET", "/state", retry=True)
        self.assertEqual(len(self.created), 4)
        self.assertTrue(transport._stale)
        fresh = self.device(http_response(b"ok"))
        self.backends.append(FakeBackend(fresh))
        with self.assertLogs("dongting.transport", level="WARNING"):
            self.assertEqual(channel.request("GET", "/state", retry=True)[2], b"ok")
        self.assertEqual(len(self.created), 5)

    def test_non_replayable_request_fails_once_but_next_call_reconnects(self):
        stale = self.device(
            write_error=usb.core.USBError("No such device", errno=errno.ENODEV)
        )
        self.backends = [FakeBackend(stale)]
        channel = transport.Channel(11, 1)
        with self.assertRaises(usb.core.USBError):
            channel.request("POST", "/ipp/print", b"%PDF", retry=False)
        self.assertEqual(len(self.created), 1)
        self.assertEqual(stale.writes, [])
        self.assertEqual(self.disposed, [stale])
        self.assertTrue(transport._stale)
        fresh = self.device(http_response(b"ok"))
        self.backends.append(FakeBackend(fresh))
        with self.assertLogs("dongting.transport", level="WARNING"):
            self.assertEqual(channel.request("GET", "/state", retry=True)[2], b"ok")
        self.assertEqual(len(self.created), 2)

    def test_access_error_is_not_treated_as_disconnect(self):
        denied = self.device(
            write_error=usb.core.USBError("Access denied", errno=errno.EACCES)
        )
        backend = FakeBackend(denied)
        self.backends = [backend]
        channel = transport.Channel(11, 1)
        with self.assertRaises(usb.core.USBError):
            channel.request("GET", "/state", retry=True)
        self.assertEqual(len(self.created), 1)
        self.assertFalse(transport._stale)
        self.assertEqual(self.disposed, [denied])

    def test_timeout_invalidates_cache_but_is_not_retried(self):
        slow = self.device(
            write_error=usb.core.USBError("Operation timed out", errno=errno.ETIMEDOUT)
        )
        self.backends = [FakeBackend(slow)]
        channel = transport.Channel(11, 1)
        with self.assertRaises(usb.core.USBError):
            channel.request("GET", "/state", retry=True)
        self.assertEqual(len(self.created), 1)
        self.assertEqual(self.disposed, [slow])
        self.assertTrue(transport._stale)
        fresh = self.device(http_response(b"ok"))
        self.backends.append(FakeBackend(fresh))
        with self.assertLogs("dongting.transport", level="WARNING"):
            self.assertEqual(channel.request("GET", "/state", retry=True)[2], b"ok")
        self.assertEqual(len(self.created), 2)

    def test_find_error_invalidates_and_retries(self):
        bad = FakeBackend(
            find_error=usb.core.USBError("Input/output error", errno=errno.EIO)
        )
        fresh = self.device(http_response(b"ok"))
        self.backends = [bad, FakeBackend(fresh)]
        channel = transport.Channel(11, 1)
        with self.assertLogs("dongting.transport", level="WARNING"):
            status, _, data = channel.request("GET", "/state", retry=True)
        self.assertEqual((status, data), (200, b"ok"))
        self.assertEqual(len(self.created), 2)

    def test_late_invalidation_does_not_discard_newer_context(self):
        old = self.device(http_response(b"old"))
        new = self.device(http_response(b"new"))
        self.backends = [FakeBackend(old), FakeBackend(new)]
        channel = transport.Channel(11, 1)
        self.assertEqual(channel.request("GET", "/state", retry=True)[2], b"old")
        old_generation = transport._generation
        transport._invalidate(old_generation)
        with self.assertLogs("dongting.transport", level="WARNING"):
            self.assertEqual(channel.request("GET", "/state", retry=True)[2], b"new")
        self.assertEqual(transport._generation, old_generation + 1)
        transport._invalidate(old_generation)
        self.assertFalse(transport._stale)
        self.assertEqual(channel.request("GET", "/state", retry=True)[2], b"new")
        self.assertEqual(len(self.created), 2)


class PrinterTransportTest(TransportHarness, unittest.TestCase):
    def setUp(self):
        super().setUp()
        patcher = patch.object(printer, "print_channel", transport.Channel(11, 1))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_status_query_reconnects(self):
        stale = self.device(
            ipp=True,
            write_error=usb.core.USBError("No such device", errno=errno.ENODEV),
        )
        fresh = self.device(ipp=True)
        self.backends = [FakeBackend(stale), FakeBackend(fresh)]
        with self.assertLogs("dongting.transport", level="WARNING"):
            self.assertEqual(printer.command(11), {})
        self.assertEqual(len(self.created), 2)
        self.assertEqual(len(fresh.writes), 1)
        self.assertIn(b"application/ipp", fresh.writes[0])

    def test_print_job_failure_before_write_is_not_replayed(self):
        stale = self.device(
            ipp=True,
            write_error=usb.core.USBError("No such device", errno=errno.ENODEV),
        )
        self.backends = [FakeBackend(stale)]
        with self.assertRaises(usb.core.USBError):
            printer.command(2, b"", b"%PDF-1.4 test")
        self.assertEqual(len(self.created), 1)
        self.assertEqual(stale.writes, [])
        self.assertTrue(transport._stale)
        fresh = self.device(ipp=True)
        self.backends.append(FakeBackend(fresh))
        with self.assertLogs("dongting.transport", level="WARNING"):
            self.assertEqual(printer.command(11), {})
        self.assertEqual(len(self.created), 2)

    def test_print_job_lost_ack_is_not_replayed(self):
        lost = self.device(
            ipp=True, read_error=usb.core.USBError("No such device", errno=errno.ENODEV)
        )
        self.backends = [FakeBackend(lost)]
        with self.assertRaises(usb.core.USBError):
            printer.command(2, b"", b"%PDF-1.4 test")
        self.assertEqual(len(self.created), 1)
        self.assertEqual(len(lost.writes), 1)
        self.assertIn(b"%PDF-1.4 test", lost.writes[0])
        self.assertTrue(transport._stale)


if __name__ == "__main__":
    unittest.main()
