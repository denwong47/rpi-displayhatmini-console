Use this docker compose to build the `lgpio` package without
affecting the host machine.

The installation still need to be performed on the host machine;
after running

```sh
docker compose run builder
```

do

```sh
cd bin
make install
```
