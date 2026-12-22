Use this docker compose to build the `lgpio` package without
affecting the host machine.

Run this in this directory:

```sh
docker compose run --rm builder
```

The result goes into `bin/`. Build on a machine with the same architecture as
the Raspberry Pi: an Apple silicon Mac matches 64-bit Raspberry Pi OS.

`sudo make install` in the root of this repository then installs the library
from `bin/` on the Raspberry Pi; there is no need to run `make install` in
`bin/` itself.
