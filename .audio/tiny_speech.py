"""Offline Persian TinyASR. Each scan owns its model and its decoding state."""
import ctypes as C
import gzip
import json
import os
import weakref

import numpy as np


def library(path):
    dll=C.CDLL(str(path))
    ptr,size,uint,string=C.c_void_p,C.c_size_t,C.c_uint32,C.c_char_p
    def bind(name,result,*args):
        fn=getattr(dll,'tinyasr_'+name)
        fn.argtypes=args
        fn.restype=result
    bind('version',uint)
    if dll.tinyasr_version()!=10:
        raise RuntimeError('نسخهٔ موتور TinyASR سازگار نیست.')
    bind('load',ptr,string,size,string,size,ptr,size)
    bind('set_threads',None,ptr,uint)
    bind('free',None,ptr)
    bind('file_new',ptr,ptr,string,uint,ptr,size)
    bind('file_push',None,ptr,ptr,size)
    bind('file_next',string,ptr)
    bind('file_finish',None,ptr)
    bind('file_free',None,ptr)
    return dll


class Persian:
    def __init__(self,assets,models):
        self.api=library(assets/'tinyasr.dll')
        def unpack(name):
            with gzip.open(models/name,'rb') as f:
                return f.read()
        asr=unpack('fa.tzf.gz')
        vad=unpack('silero_vad.onnx.gz')
        err=C.create_string_buffer(1024)
        self.handle=self.api.tinyasr_load(asr,len(asr),vad,len(vad),err,len(err))
        if not self.handle:raise RuntimeError(err.value.decode('utf8','replace'))
        self.close=weakref.finalize(self,self.api.tinyasr_free,self.handle)
        self.api.tinyasr_set_threads(self.handle,min(4,os.cpu_count() or 1))

    def read(self,samples,check=lambda:None):
        """16 kHz mono float samples to (start, end, text) in seconds."""
        api=self.api
        err=C.create_string_buffer(1024)
        f=api.tinyasr_file_new(self.handle,b'fa',4,err,len(err))
        if not f:raise RuntimeError(err.value.decode('utf8','replace'))
        words=[]
        def drain():
            while True:
                check()
                part=api.tinyasr_file_next(f)
                if not part:break
                for w in json.loads(part):
                    token=w['text'].strip()
                    if token and w['end']>w['start']:
                        words.append((w['start'],w['end'],token))
        try:
            for i in range(0,len(samples),16000*4):
                check()
                block=np.array(samples[i:i+16000*4],dtype=np.float32,copy=True)
                np.clip(block,-1,1,out=block)
                api.tinyasr_file_push(f,block.ctypes.data,len(block))
                drain()
            api.tinyasr_file_finish(f)
            drain()
            return words
        finally:
            api.tinyasr_file_free(f)
