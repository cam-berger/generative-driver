"""Simulated devices behind the kit's own stream adapter, for reproducing the two gaps. No hardware, no model run."""
import sys
from interface_runtime.transports import _Stream
from interface_runtime import checks


class FakeSerial:
    """pyserial-like handle over a device function: bytes written go to the device, its output is read back."""
    def __init__(self, device, chunk=0):
        self.device, self.chunk = device, chunk
        self.rx = bytearray()
        self.timeout = self.write_timeout = None
    @property
    def in_waiting(self):
        return min(len(self.rx), self.chunk or len(self.rx))
    def write(self, data):
        self.rx += self.device(bytes(data))
        return len(data)
    def read(self, size):
        size = min(size, self.chunk or size)
        out = bytes(self.rx[:size]); del self.rx[:size]
        return out
    def close(self):
        pass


def factory(device_maker, chunk=0):
    def open_(channel, binding):
        return _Stream(FakeSerial(device_maker(), chunk), 'uart')
    return open_


def crc(data):
    return checks.encode('crc16_modbus', data, 'little')


def modbus_slave():
    """Unit 1, holding registers 0..19. FC 03 and 06; an address outside gets exception 02, as the standard says."""
    regs = {i: 0 for i in range(20)}
    regs[0], regs[1] = 0x1234, 0x0102
    def device(tx):
        if len(tx) != 8 or tx[0] != 1 or crc(tx[:-2]) != tx[-2:]:
            return b''
        fc, addr, val = tx[1], int.from_bytes(tx[2:4], 'big'), int.from_bytes(tx[4:6], 'big')
        if fc == 3:
            if addr + val > 20:
                body = bytes([1, 0x83, 2])
            else:
                data = b''.join(regs[a].to_bytes(2, 'big') for a in range(addr, addr + val))
                body = bytes([1, 3, len(data)]) + data
        elif fc == 6:
            if addr >= 20:
                body = bytes([1, 0x86, 2])
            else:
                regs[addr] = val
                return tx
        else:
            body = bytes([1, fc | 0x80, 1])
        return body + crc(body)
    return device


def shell(prompt=b'> ', echo_end=b'\r\n'):
    """A console that echoes the line it was sent, answers, then prints a prompt with no line ending."""
    state = {'level': 40}
    def device(tx):
        if not tx:
            return b''
        line = tx.rstrip(b'\r\n')
        out = line + echo_end
        words = line.decode('ascii', 'replace').split()
        if words == ['id']:
            out += b'SH1 console v2\r\n'
        elif words == ['help']:
            out += b'help: list commands\r\nlevel <n>: set level\r\nstat: show state\r\n'
        elif words == ['stat']:
            out += b'level=%d\r\n' % state['level']
        elif len(words) == 2 and words[0] == 'level' and words[1].isdigit() and int(words[1]) <= 100:
            state['level'] = int(words[1]); out += b'OK\r\n'
        elif words and words[0] == 'quote':
            out += b"usage: quote <text> [n]\r\nprints text n times\r\n"
        else:
            out += b'ERR unknown command\r\n'
        return out + prompt
    return device
