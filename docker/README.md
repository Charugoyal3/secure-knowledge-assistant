# Offline wheels (optional)

To build the image without network access to PyPI, place the wheels for `requirements.txt` in `docker/wheels/` and build with:

```bash
SKA_OFFLINE_BUILD=1 docker compose build
```

`docker/wheels/` is gitignored; only this README is tracked so that the `docker/` directory always exists for the build.
