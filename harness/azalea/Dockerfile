# Runtime image for the Azalea test client. harness/azalea/build.sh builds the binary on
# the host first. The binary links against the host glibc, so the base image is the same
# pinned Arch Linux image as harness/coagulate/Dockerfile.
FROM archlinux@sha256:ff915a70e9b20e35d4bd0b596df4d5955ad252c3df03b9fcc8f71890ea5ae334

COPY --chmod=0755 bin/azalea-join /usr/local/bin/azalea-join

USER 65534:65534
ENTRYPOINT ["/usr/local/bin/azalea-join"]