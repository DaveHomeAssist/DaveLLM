# Prop store

Keeps track of a theater's props: what there is, where it is, and who borrowed it.

```
python -m propstore.cli --data store.json add "Brass lamp" --count 4 --location "Shelf A" --price 1250
python -m propstore.cli --data store.json lend "Brass lamp" "Tech crew" --count 1
python -m propstore.cli --data store.json report
```

Props are lent for 14 days unless `settings.json` says otherwise. See `docs/usage.md` for every
command and `docs/settings.md` for the settings.

Run the tests with `python -m pytest`.
