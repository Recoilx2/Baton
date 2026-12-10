# pantry

A small command-line pantry tracker. Python 3.9 or newer, no dependencies.

```
python3 -m pantry add rice 2 --unit kg --expires 2027-01-31
python3 -m pantry add pasta 500 --unit g
python3 -m pantry list
```

Items are kept in `~/.pantry.json`; set `PANTRY_FILE` or pass `--file PATH` to use another file. Adding an item that already exists adds to its quantity.

Run the tests with `python3 -m unittest discover -s tests`.
