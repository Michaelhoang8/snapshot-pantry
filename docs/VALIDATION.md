# What was tested

## The jars

`python -m jars.prove` starts PostgreSQL, puts in real earthquakes one at a time, and takes a full copy on each of the last two nights. A second server follows along and `pg_receivewal` writes down every change. Then the database is lost, and every way back is really tried: the second server, each night's copy on its own, each night's copy plus the changes, and the unplugged copy.

That's done at three different times, with and without someone deleting everything first. One copy is also damaged on purpose, and `pg_verifybackup` has to notice. The results for all 32 mixes of habits and all 4 disasters are in [proof.json](../jars/proof.json), and a test checks that the page gives the same 384 answers.

GitHub runs it again on every push, and the numbers have to come out exactly the same.

## The backup app

The [seven recorded runs](../evidence/native-portable/index.json) are real PostgreSQL copies and restores, with the ZIPs they produced. A [separate run](../evidence/lifecycle-portable/qualification.json) stops jobs in the middle: once by asking, once by killing the worker, and once by killing the whole app. Each time it checks that nothing half-finished is counted as a good copy.

`verify_recovery.py` shares no code with the app. It reads the original earthquake file, checks every restored record, and works out the fingerprint of every file in the copy again.

```sh
python -m unittest discover -s tests
node --test tests/rules.test.mjs
python -m jars.prove
python scripts/verify_recovery.py --artifact evidence/native-portable/before_bulk_delete-none.zip --capture evidence/native-portable/capture.zip --receipt evidence/native-portable/before_bulk_delete-none.json
```

GitHub also makes a copy and restores it by clicking through the app in a browser.
