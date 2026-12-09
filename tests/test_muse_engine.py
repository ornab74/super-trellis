"""Offline tests: no model/network/GPU operations are performed."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'forge'))
import muse_engine as m


def completion(content, finish='stop', reasoning=''):
    return {'choices': [{'finish_reason': finish, 'message': {'content': content, 'reasoning_content': reasoning}}],
            'timings': {'predicted_per_second': 70, 'draft_n': 20, 'draft_n_accepted': 15}}


PLAN = {'genre': 'racing', 'world_style': 'neon_city', 'weather': 'rain', 'buildings_per_block': 5,
        'blocks_radius': 2, 'cell_size_m': 80, 'mission': 'Open the garage, then race through the district',
        'vehicle': 'Pearl white Hayabusa', 'game_title': 'Midnight Burnout', 'seed': 42}


class MuseTests(unittest.TestCase):
    def test_cuda_archive_links(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            tar = path / 'runtime.tgz'
            with tarfile.open(tar, 'w:gz') as t:
                for leaf in sorted(m.CUDA_REQUIRED):
                    item = tarfile.TarInfo('release/' + leaf + '.1')
                    data = leaf.encode(); item.size = len(data)
                    t.addfile(item, io.BytesIO(data))
                    alias = tarfile.TarInfo('release/' + leaf)
                    alias.type = tarfile.SYMTYPE; alias.linkname = leaf + '.1'
                    t.addfile(alias)
                item = tarfile.TarInfo('release/libcuda.so.1'); item.size=4
                t.addfile(item, io.BytesIO(b'stub'))
            records = m.extract_cuda(tar, path/'dest')
            self.assertTrue(m.CUDA_REQUIRED.issubset(records))
            self.assertNotIn('libcuda.so.1', records)
            for name in m.CUDA_REQUIRED:
                self.assertEqual(records[name], hashlib.sha256(name.encode()).hexdigest())
                self.assertFalse((path/'dest'/name).is_symlink())
                self.assertEqual((path/'dest'/name).stat().st_ino, (path/'dest'/(name+'.1')).stat().st_ino)

    def test_cuda_archive_rejects_escaping_link(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td); tar = path/'bad.tgz'
            with tarfile.open(tar,'w:gz') as t:
                for name in m.CUDA_REQUIRED:
                    a = tarfile.TarInfo('release/'+name)
                    a.type=tarfile.SYMTYPE; a.linkname='../../outside'
                    t.addfile(a)
            with self.assertRaises(RuntimeError): m.extract_cuda(tar, path/'dest')

    def test_isolated_env_and_gpu_flags(self):
        with patch.dict('os.environ', {'LD_LIBRARY_PATH':'/old/conda', 'LLAMA_ARG_N_GPU_LAYERS':'0', 'GGML_BACKEND_PATH':'/wrong'}, clear=True):
            tool = Path('/opt/llama/llama-server')
            env = m.runtime_environment(tool, Path('/opt/cuda12.8'))
            self.assertEqual(env['LD_LIBRARY_PATH'], '/opt/cuda12.8:/opt/llama')
            self.assertEqual(env['GGML_CUDA_PDL'], '0')
            self.assertNotIn('LLAMA_ARG_N_GPU_LAYERS', env)
            self.assertNotIn('GGML_BACKEND_PATH', env)
            args = m.server_arguments(tool, Path('/model.gguf'), Path('/draft.gguf'), 'CUDA0', 8000)
            for flag, val in [('--device','CUDA0'),('--spec-draft-device','CUDA0'),('-ngl','99'),('-ngld','99'),('--spec-type','draft-dflash'),('-np','1'),('-c','32768'),('-fa','on'),('--reasoning-budget','2048')]:
                self.assertEqual(args[args.index(flag)+1], val)

    def test_gpu_pid_accounting(self):
        with patch.object(m.subprocess,'run', return_value=m.subprocess.CompletedProcess([],0,'123, 17310\n456, 32000\n123, 512\n','')):
            self.assertEqual(m.pid_gpu_mib(123),17822)
            self.assertEqual(m.pid_gpu_mib(99),0)

    def test_reasoning_only_retry(self):
        calls=[]
        def fake(payload):
            calls.append(payload)
            if len(calls)==1:return completion('', 'length', 'thinking but no answer')
            return completion(json.dumps(PLAN))
        data=m.request_json(m.PLAN_POLICY, 'Hayabusa', m.PLAN_SCHEMA, stage='world', transport=fake)
        self.assertEqual(data,PLAN)
        self.assertEqual(len(calls),2)
        self.assertGreater(calls[1]['max_tokens'],calls[0]['max_tokens'])
        self.assertEqual(calls[1]['chat_template_kwargs']['reasoning_strength'],'low')
        self.assertNotIn('thinking but no answer',json.dumps(calls[1]))

    def test_invalid_json_fails_closed(self):
        with self.assertRaises(RuntimeError):
            m.request_json(m.PLAN_POLICY, 'test', m.PLAN_SCHEMA, stage='world', transport=lambda _:completion('{"weather":"snow"}'))

    def test_schema_http_fallback_still_validates(self):
        calls=[]
        def fake(payload):
            calls.append(payload)
            if len(calls)==1:raise urllib.error.HTTPError('http://127.0.0.1',400,'bad schema',None,None)
            return completion(json.dumps(PLAN))
        self.assertEqual(m.request_json(m.PLAN_POLICY,'test',m.PLAN_SCHEMA,stage='world',transport=fake),PLAN)
        self.assertEqual(calls[1]['response_format']['type'],'json_object')

    def test_blueprint_interaction_priority(self):
        d={'entities': [dict(id='player_asset', controller='vehicle', controllable=True,capabilities=['drive','burnout']),
                        dict(id='a_garage',controller='static',controllable=False,capabilities=['open','inspect'])],
           'objectives':[dict(action='burnout',target='player_asset'),dict(action='open',target='a_garage'),dict(action='reach',target='')]}
        self.assertEqual(m.blueprint_semantics(d),d)
        d['objectives'][1]['action']='inspect'
        with self.assertRaises(ValueError): m.blueprint_semantics(d)

    def test_schema_numeric_bounds_and_types(self):
        for patch_ in ({'seed':True},{'cell_size_m':1000},{'genre':'platformer'},{'bad':1}):
            with self.assertRaises(ValueError):m.check_schema({**PLAN, **patch_}, m.PLAN_SCHEMA)

if __name__ == '__main__':unittest.main()
