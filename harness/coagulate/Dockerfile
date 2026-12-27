# Runtime image for Coagulate. harness/run.sh builds the binary on the host first
# (blood build coagulate.main -o harness/coagulate/bin/coagulate). The binary links against
# glibc 2.42 or later, so the base image is Arch Linux, pinned by digest.
FROM archlinux@sha256:ff915a70e9b20e35d4bd0b596df4d5955ad252c3df03b9fcc8f71890ea5ae334

# Online mode calls the session service with curl over HTTPS; the pinned base image has curl and the CA
# bundle, and the build fails if a new base image does not.
RUN curl --version > /dev/null && test -s /etc/ssl/certs/ca-certificates.crt

COPY --chmod=0755 bin/coagulate /usr/local/bin/coagulate
COPY --chmod=0755 entrypoint.sh /usr/local/bin/coagulate-entrypoint

USER 65534:65534
WORKDIR /data
EXPOSE 25565 25575
ENTRYPOINT ["/usr/local/bin/coagulate-entrypoint"]
