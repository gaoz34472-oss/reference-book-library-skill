"""Exclusive book-cache builds and conservative cleanup of marked failures."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import uuid
import warnings

PENDING='.pending.json'


def exists_checked(path):
    # Path.exists/lexists can hide access errors; those must never authorize deletion.
    try:path.lstat()
    except FileNotFoundError:return False
    return True


def plain_path(path):
    """Reject symlinks and Windows junction/reparse points before any deletion."""
    info=path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400):
        raise ValueError('Cache cleanup refuses a linked path: '+str(path))


def guarded_root(home):
    home=Path(home).absolute()
    if exists_checked(home):plain_path(home)
    generations=home/'generations'
    if exists_checked(generations):plain_path(generations)
    registry=home/'.pending'
    if exists_checked(registry):plain_path(registry)
    return home


def active_generation(home):
    home=guarded_root(home); pointer=home/'current.json'
    try:
        if not exists_checked(pointer):return None
        plain_path(pointer)
        relative=Path(json.loads(pointer.read_text(encoding='utf-8'))['generation'])
        if len(relative.parts)!=2 or relative.parts[0]!='generations' or not re.fullmatch(r'[0-9a-f]{32}',relative.parts[1]):
            raise ValueError('Invalid generation path')
        target=home/relative
        plain_path(target)
        if not target.is_dir() or target.resolve().parent!=(home/'generations').resolve():
            raise ValueError('Invalid generation directory')
        return target
    except (OSError,ValueError,KeyError,TypeError) as error:
        raise ValueError('Invalid active cache pointer; restore it before automatic cleanup: '+str(error)) from error


@contextmanager
def build_lock(home):
    home=guarded_root(home); home.mkdir(parents=True,exist_ok=True)
    path=home/'.build.lock'
    if exists_checked(path):plain_path(path)
    with path.open('a+b') as stream:
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError('Another book-cache build may be running; could not acquire its build lock.') from error
        try:
            if not os.fstat(stream.fileno()).st_size:stream.write(b'0'); stream.flush()
            yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def mark_pending(generation):
    (generation/PENDING).write_text(json.dumps({'schema':1,'generation':generation.name}),encoding='utf-8')


def valid_record(marker,token):
    if not exists_checked(marker):return False
    plain_path(marker)
    data=json.loads(marker.read_text(encoding='utf-8'))
    return isinstance(data,dict) and type(data.get('schema')) is int and data=={'schema':1,'generation':token}


def has_pending_marker(generation):
    if not exists_checked(generation):return False
    plain_path(generation)
    return valid_record(generation/PENDING,generation.name)


def register_pending(home,generation):
    """Record ownership outside the directory before creation/deletion can be interrupted."""
    root=guarded_root(home)/'.pending'; root.mkdir(exist_ok=True)
    record=root/(generation.name+'.json')
    if exists_checked(record):
        if not valid_record(record,generation.name):raise ValueError('Invalid pending ownership record: '+str(record))
    else:
        with record.open('x',encoding='utf-8') as stream:
            json.dump({'schema':1,'generation':generation.name},stream)


def forget_pending(home,generation):
    # The external record is last, so interruption cannot orphan undeleted payload.
    for marker in (generation/PENDING,home/'.pending'/(generation.name+'.json')):
        if exists_checked(marker):plain_path(marker); marker.unlink()


def report_cleanup(message,primary=None):
    if primary is not None:primary.add_note(message)
    try:warnings.warn(message,RuntimeWarning,stacklevel=2)
    except Exception:
        # In -W error mode, diagnostics must not replace the original build exception.
        try:sys.stderr.write('RuntimeWarning: '+message+'\n')
        except Exception:pass


def remove_failed(home,generation):
    """Call only under build_lock for an owned attempt or validated pending marker."""
    home=guarded_root(home); generation=Path(generation).absolute()
    expected=home/'generations'/generation.name
    if not re.fullmatch(r'[0-9a-f]{32}',generation.name) or generation!=expected:
        raise ValueError('Cache cleanup target is not an owned generation.')
    active=active_generation(home)
    if not exists_checked(generation):
        forget_pending(home,generation)
        return
    plain_path(generation)
    if generation.resolve().parent!=(home/'generations').resolve():
        raise ValueError('Cache cleanup target escapes its generation directory.')
    if active==generation:
        forget_pending(home,generation)
        return
    def failed_walk(error):raise error
    for directory,dirs,files in os.walk(generation,followlinks=False,onerror=failed_walk):
        for name in dirs+files:plain_path(Path(directory)/name)
    shutil.rmtree(generation)
    forget_pending(home,generation)


def try_cleanup(home,generation,primary=None):
    try:remove_failed(home,generation)
    except (OSError,ValueError) as error:
        report_cleanup('Automatic cache cleanup could not finish for '+str(generation)+': '+str(error),primary)


def recover_pending(home):
    """Recover only marked attempts after acquiring the exclusive OS build lock."""
    home=guarded_root(home)
    active=active_generation(home)  # Fail closed before touching any candidate.
    root=home/'generations'; registry=home/'.pending'
    tokens={path.name for path in root.iterdir() if re.fullmatch(r'[0-9a-f]{32}',path.name)} if exists_checked(root) else set()
    if exists_checked(registry):
        tokens.update(path.stem for path in registry.iterdir() if re.fullmatch(r'[0-9a-f]{32}\.json',path.name))
    for token in sorted(tokens):
        generation=root/token
        try:
            inner=has_pending_marker(generation)
            registered=valid_record(registry/(token+'.json'),token)
            if inner or registered:
                register_pending(home,generation)
                if generation==active:remove_failed(home,generation)
                else:try_cleanup(home,generation)
        except (OSError,ValueError) as error:
            if generation==active:
                raise ValueError('Cannot finalize the active cache generation before publishing another: '+str(error)) from error
            report_cleanup('Automatic cache cleanup skipped '+str(generation)+': '+str(error))


@contextmanager
def new_generation(home):
    """Retain a published result even if interruption follows pointer replacement."""
    home=guarded_root(home); generation=home/'generations'/uuid.uuid4().hex
    if exists_checked(generation):raise ValueError('Generation already exists; refusing to reuse it.')
    register_pending(home,generation)
    created=False
    try:
        generation.mkdir(parents=True)
        created=True
        mark_pending(generation)
        yield generation
    except BaseException as error:
        if created:try_cleanup(home,generation,error)
        else:
            try:
                record=home/'.pending'/(generation.name+'.json'); plain_path(record); record.unlink()
            except OSError as cleanup_error:
                report_cleanup('Automatic cache cleanup could not remove the unused ownership record: '+str(cleanup_error),error)
        raise
    else:
        # Publication is determined by the pointer, never by a vulnerable local flag.
        if active_generation(home)!=generation:
            try_cleanup(home,generation)
            raise ValueError('Book-cache build ended without publishing its generation.')
        try_cleanup(home,generation)
