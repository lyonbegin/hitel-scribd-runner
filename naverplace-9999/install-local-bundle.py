#!/usr/bin/env python3
"""Install the previously delivered V13 source ZIP into the new 9999 environment.
Only local package installation and DB status verification. Does not start collection."""
import argparse, hashlib, os, shutil, sqlite3, stat, tempfile, zipfile
from pathlib import Path, PurePosixPath

DIGEST='1969747ad28f36757fe96471e039308ffdb1a4cf1cf62ba831c6e7bbe522f2ed'
BASE=Path.home()/'HITEL-NaverPlace-9999'
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('bundle',type=Path)
    a=p.parse_args()
    os.umask(0o077)
    assert BASE.is_dir() and not BASE.is_symlink()
    assert a.bundle.is_file() and not a.bundle.is_symlink()
    assert hashlib.sha256(a.bundle.read_bytes()).hexdigest()==DIGEST, 'BUNDLE_SHA256_MISMATCH'
    src=BASE/'source';db=BASE/'database-v1'/'place-research-v1.sqlite3'
    assert db.is_file() and not db.is_symlink()
    assert src.is_dir() and not src.is_symlink()
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:
        c.execute('PRAGMA query_only=ON')
        assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
    with tempfile.TemporaryDirectory(dir=BASE,prefix='.install-') as td:
        stage=Path(td)/'source';stage.mkdir()
        with zipfile.ZipFile(a.bundle) as z:
            infos=z.infolist()
            assert len(infos)==43 and sum(i.file_size for i in infos)<1000000
            assert not z.testzip()
            for i in infos:
                q=PurePosixPath(i.filename)
                assert not q.is_absolute() and '..' not in q.parts and not stat.S_ISLNK(i.external_attr>>16)
                assert not i.is_dir() and not q.name.endswith(('.sqlite3','.jsonl','.db'))
                target=stage.joinpath(*q.parts)
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(z.read(i))
                if target.suffix=='.py':compile(target.read_bytes(),str(target),'exec')
        for line in (stage/'SOURCE_SHA256.txt').read_text().splitlines():
            expected,rel=line.split('  ',1)
            assert hashlib.sha256((stage/rel).read_bytes()).hexdigest()==expected,rel
        for f in src.rglob('*'):
            if f.is_symlink():raise RuntimeError('EXISTING_SYMLINK')
            if f.is_file():
                rel=f.relative_to(src)
                assert (stage/rel).is_file() and f.read_bytes()==(stage/rel).read_bytes(), 'EXISTING_FILE_DIFFERS '+str(rel)
        backup=BASE/'backup'/'source-before-complete-v13'
        assert not backup.exists()
        src.rename(backup)
        try:stage.rename(src)
        except BaseException:backup.rename(src);raise
        (src/'run-mac.sh').chmod(0o700)
    print('BUNDLE_INSTALLED 43 FILES')
    print('DB_PRESERVED',db.name)
    print('COLLECTOR_NOT_STARTED')
if __name__=='__main__':main()
