$env:PYTHONPATH = "backend;engine;."
python -m pytest engine/tests tests/integration -v --cov=astrax_engine --cov=app
exit $LASTEXITCODE
