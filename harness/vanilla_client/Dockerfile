# Runtime for an unmodified vanilla Minecraft client in the isolated lab.
# Packages are installed at build time only; the container runs on the internal lab network.
# Java 25 comes from the Temurin base image (Ubuntu 24.04), the same major version as the host.
FROM eclipse-temurin:25-jre-noble@sha256:e1f573688f5faf6da5726c0edc3a52bfd8b160f512532ba3aa5a37a79d5c9ffb

RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      python3 python3-pil \
      xvfb xauth x11-utils xdotool imagemagick \
      libgl1 libegl1 libglx-mesa0 libgl1-mesa-dri libgles2 \
      libx11-6 libxext6 libxrandr2 libxi6 libxcursor1 libxfixes3 libxss1 libxtst6 \
      libxinerama1 libxxf86vm1 libxkbcommon0 libxkbcommon-x11-0 libxcb1 \
      procps fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

# The client tools are the harness.vanilla_client package; the image needs only these modules.
COPY __init__.py launch.py session.py walk.py compare.py options.txt /opt/lab/harness/vanilla_client/
RUN touch /opt/lab/harness/__init__.py
WORKDIR /opt/lab

# SDL's GLX path finds no matching visual on Xvfb; EGL on X11 with llvmpipe works.
# The client tries Vulkan first; there is no Vulkan driver in the image, so it uses OpenGL.
ENV CLIENT_DIR=/mc \
    HOME=/tmp \
    DISPLAY=:99 \
    LIBGL_ALWAYS_SOFTWARE=1 \
    GALLIUM_DRIVER=llvmpipe \
    LP_NUM_THREADS=4 \
    SDL_VIDEO_DRIVER=x11 \
    SDL_VIDEO_FORCE_EGL=1 \
    SDL_AUDIO_DRIVER=dummy \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/lab

ENTRYPOINT ["python3", "-m", "harness.vanilla_client.session"]