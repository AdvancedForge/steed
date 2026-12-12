"""A stand-in for the desktop keyring, so tests never touch yours."""

import nacl.utils


class FakeKeys:
    key_value = nacl.utils.random(32)

    def key(self, create=True):
        return self.key_value
