# The image every agent runs in.
#
# This platform consumed a base image for as long as it could defend doing so. It stopped when
# the image gate fired twice in seventeen days on the same cause: Debian published a fix, the
# official image was not rebuilt against it, and there was no digest to move to. Consuming an
# image means waiting for somebody else to patch it, which is not a supply chain position, it
# is a hope.
#
# Two things change by building it. The packages can be updated here, so a published Debian fix
# reaches the sandbox without waiting for anybody. And the result is ours, so it can be signed
# by an identity this platform can name, which is the half of D10 that has been a declared gap
# since the beginning.
#
# What is given up, said plainly: this build is not reproducible. `apt-get upgrade` installs
# whatever Debian is serving at the moment it runs, so two builds of this file a week apart are
# different images. That is the trade and it is the right way round. The output is pinned by
# digest in supply/pinned.toml and nothing runs except that digest, so what is fixed is the
# thing that executes rather than the recipe that produced it.
#
# See docs/decisions.md D17.

FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

# The only reason this file exists. No packages are added: an agent sandbox with more in it is
# a larger thing to defend, and every addition is one more component in the bill of materials
# somebody has to account for.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# The runtime passes --user 65534:65534 on every invocation and does not rely on this, but an
# image whose default is root is one bad invocation away from running as root.
USER 65534:65534

# Nothing is baked in to run. The runtime supplies the command, and an image with a useful
# default entrypoint is an image that does something when somebody forgets to say what.
