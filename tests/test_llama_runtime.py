#!/usr/bin/env python3
"""Offline regression for complete, SHA256-locked llama.cpp shared libraries."""
from __future__ import annotations
import hashlib
import importlib.util
import io
import pathlib
import sys
import tarfile
import tempfile

BASE=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('trellis_llama_test',BASE/'forge/trellis_forge.py')
assert spec and spec.loader
forge=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=forge
spec.loader.exec_module(forge)

with tempfile.TemporaryDirectory(prefix='trellis-llama-runtime-') as tmp:
    root=pathlib.Path(tmp)
    (root/'tools').mkdir()
    archive=root/'tools/llama-cuda12.8-b12821.tar.gz'
    executable=pathlib.Path('/usr/bin/echo')
    assert executable.is_file()
    with tarfile.open(archive,'w:gz') as tar:
        def regular(name,body):
            info=tarfile.TarInfo(name)
            info.size=len(body)
            info.mode=0o755 if name.endswith('/llama-server') else 0o644
            tar.addfile(info,io.BytesIO(body))
        regular('release/bin/llama-server',executable.read_bytes())
        regular('release/bin/libllama-server-impl.so',b'synthetic support library')
        regular('release/bin/libllama.so.0',b'synthetic versioned library')
        regular('release/bin/libggml.so',b'synthetic ggml')
        regular('release/docs/not-for-runtime.txt',b'ignored')
        sym=tarfile.TarInfo('release/bin/libllama.so')
        sym.type=tarfile.SYMTYPE
        sym.linkname='libllama.so.0'
        tar.addfile(sym)
    forge.LLAMA_PINNED_SHA256=hashlib.sha256(archive.read_bytes()).hexdigest()
    result=forge.download_llama(root,approve=True)
    folder=root/'tools/llama-b12821'
    assert result['files']==5,result
    assert (folder/'libllama-server-impl.so').is_file()
    assert (folder/'libllama.so').read_bytes()==b'synthetic versioned library'
    assert not (folder/'not-for-runtime.txt').exists()
    receipt=forge.read_json(root/'tools/llama.lock.json')
    assert len(receipt['files'])==5
    for rec in receipt['files']:
        p=folder/rec['file']
        assert forge.sha256(p)==rec['sha256']
    # The existing pinned archive must never be accepted after silent tampering.
    archive.write_bytes(archive.read_bytes()+b'corrupt')
    try: forge.download_llama(root,approve=True)
    except RuntimeError as e: assert 'SHA256' in str(e)
    else: raise AssertionError('Tampered llama archive was accepted')
print('PASS: llama.cpp shared-library extraction, archive links, SHA256 and runtime loader')
