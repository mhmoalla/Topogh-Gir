"""Prepare local build dependencies without adding them to the source archive."""
import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENDOR = HERE.parent / 'vendor' / 'tinyasr'
MODEL_URL = 'https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models/'
MODELS = {
    'fa.tzf.gz': '88dce8f9af55e337f325834222808017fe5764a35e5a8ac52375b4779808e71f',
    'silero_vad.onnx.gz': '4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13',
}
FFMPEG_INFO = 'imageio_ffmpeg-0.8.2.dist-info'
FOLDERS = ('asr', 'imageio_ffmpeg', FFMPEG_INFO, 'model', 'tiny-build')


def verify_models(folder):
    for name, expected in MODELS.items():
        with (folder / name).open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise ValueError(f'Unexpected model contents: {name}')


def from_release(exe, stage):
    # Use only the selected runtime assets. Keep the editor source intact.
    with zipfile.ZipFile(exe) as archive:
        for item in archive.infolist():
            path = Path(item.filename)
            if path.is_absolute() or path.drive or '..' in path.parts:
                raise ValueError(item.filename)
            if item.filename == 'tinyasr.dll':
                path = Path('tiny-build/tinyasr.dll')
            elif not (item.filename in {'model/'+n for n in MODELS} or
                      item.filename.startswith(('asr/', 'imageio_ffmpeg/', FFMPEG_INFO+'/'))):
                continue
            if not item.is_dir():
                target = stage / path
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open('wb') as out:
                    shutil.copyfileobj(source, out)


def compile_engine(stage):
    # This pinned Rust library has no Cargo dependencies.
    args = ['rustc', '--edition=2024', '--crate-name', 'tinyasr', '--crate-type', 'cdylib',
            '--cfg', 'feature="std"', '--cfg', 'feature="c-api"', '-C', 'opt-level=3',
            '-C', 'panic=abort', '-C', 'strip=symbols']
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        host = subprocess.check_output(['rustc', '-vV'], text=True)
        if 'host: x86_64-pc-windows-gnu' in host:
            base = Path(subprocess.check_output(['rustc','--print','sysroot'], text=True).strip())
            libs = Path('lib/rustlib/x86_64-pc-windows-gnu')
            # GNU ld cannot resolve some Persian paths on Windows.
            if not str(base).isascii():
                shutil.copytree(base / libs, work / libs)
                base = work
                args += ['--sysroot',str(base)]
            gcc = base / libs / 'bin/self-contained/x86_64-w64-mingw32-gcc.exe'
            if gcc.is_file():
                args += ['-C','link-self-contained=yes','-C','linker='+str(gcc)]
        subprocess.run(args + [str(VENDOR/'src/lib.rs'), '-o', 'tinyasr.dll'], cwd=work, check=True)
        (stage/'tiny-build').mkdir()
        shutil.copyfile(work/'tinyasr.dll',stage/'tiny-build/tinyasr.dll')


def from_source(stage):
    subprocess.run([sys.executable,'-m','pip','install','--only-binary=:all:',
                    '--target',str(stage/'asr'),'-r',str(HERE.parent/'requirements.txt')],check=True)
    for name in ('imageio_ffmpeg', FFMPEG_INFO):
        (stage/'asr'/name).rename(stage/name)
    compile_engine(stage)
    (stage/'model').mkdir()
    for name in MODELS:
        with urllib.request.urlopen(MODEL_URL+name, timeout=120) as source:
            with (stage/'model'/name).open('wb') as out:
                shutil.copyfileobj(source,out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--from-full', type=Path, help='Trusted Podcast-Full-v11.1.exe')
    mode.add_argument('--from-source', action='store_true', help='Install wheels, compile Rust and fetch models')
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        stage = Path(folder)
        if options.from_full:
            from_release(options.from_full, stage)
        else:
            from_source(stage)
        verify_models(stage/'model')
        for path in ('tiny-build/tinyasr.dll','asr/numpy/__init__.py','asr/av/__init__.py',
                     FFMPEG_INFO+'/METADATA','imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe'):
            if not (stage/path).is_file():
                raise FileNotFoundError(path)
        for name in FOLDERS:
            shutil.copytree(stage/name,HERE/name,dirs_exist_ok=True)
    print('Local assets ready.')


if __name__ == '__main__':
    main()
