FROM ubuntu:24.04 AS latestbase
ARG DEBIAN_FRONTEND=noninteractive
ARG RELEASE_JOBS=4
RUN apt-get update && apt-get install -y --no-install-recommends \
 ca-certificates git build-essential cmake ninja-build python3 python3-psutil gnupg \
 libzstd-dev zlib1g-dev libedit-dev libxml2-dev && rm -rf /var/lib/apt/lists/*
COPY apt-llvm.asc /usr/share/keyrings/apt-llvm.asc
COPY cmake.whl cmake-wheel.json /opt/cmake-vendor/
RUN python3 -c 'import hashlib,json,zipfile; from pathlib import Path; p=Path("/opt/cmake-vendor/cmake.whl"); assert hashlib.sha256(p.read_bytes()).hexdigest()==json.load(open("/opt/cmake-vendor/cmake-wheel.json"))["digests"]["sha256"]; zipfile.ZipFile(p).extractall("/opt/cmake-new")' && \
 chmod +x /opt/cmake-new/cmake/data/bin/* && ln -sf /opt/cmake-new/cmake/data/bin/cmake /usr/local/bin/cmake
RUN --mount=type=secret,id=github_ca,required=true,mode=0444 \
 --mount=type=bind,source=vendor24,target=/opt/llvm24-prefetch \
 test "$(gpg --batch --show-keys --with-colons /usr/share/keyrings/apt-llvm.asc | awk -F: '$1=="fpr" {print $10; exit}')" = "6084F3CF814B57C1CF12EFD515CF4D18AF4F7421" && \
 printf '%s\n' 'deb [signed-by=/usr/share/keyrings/apt-llvm.asc] https://apt.llvm.org/noble/ llvm-toolchain-noble main' > /etc/apt/sources.list.d/llvm-24.list && \
 apt-get -o Acquire::https::CaInfo=/run/secrets/github_ca update && \
 find /opt/llvm24-prefetch -name '*.deb' -exec cp '{}' /var/cache/apt/archives/ ';' && \
 apt-get -o Acquire::https::CaInfo=/run/secrets/github_ca install -y --no-install-recommends clang-24 lld-24 && \
 ln -sf /usr/bin/clang-24 /usr/local/bin/clang && ln -sf /usr/bin/clang++-24 /usr/local/bin/clang++ && \
 ln -sf /usr/bin/ld.lld-24 /usr/local/bin/ld.lld
COPY current.lock.json /current.lock.json
RUN --mount=type=secret,id=github_ca,required=true \
 revision="$(python3 -c 'import json; print(json.load(open("/current.lock.json"))["revision"])')" && \
 git init /src && git -C /src remote add origin https://github.com/llvm/llvm-project.git && \
 GIT_SSL_CAINFO=/run/secrets/github_ca git -C /src fetch --depth=1 origin "$revision" && \
 git -C /src checkout --detach FETCH_HEAD && test "$(git -C /src rev-parse HEAD)" = "$revision"

RUN --mount=type=cache,id=bolt-7f77fa-amd64-build,target=/build,sharing=locked \
    cmake -G Ninja -S /src/llvm -B /build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/opt/bolt \
    -DLLVM_ENABLE_ASSERTIONS=ON -DLLVM_ENABLE_PROJECTS=bolt \
    -DBOLT_CLANG_EXE=/usr/local/bin/clang -DBOLT_LLD_EXE=/usr/bin/ld.lld-24 \
    -DLLVM_TARGETS_TO_BUILD=X86 -DLLVM_PARALLEL_LINK_JOBS=1 -DLLVM_INCLUDE_TESTS=ON -DLLVM_ENABLE_ZSTD=ON && \
    cmake --build /build --parallel "$RELEASE_JOBS" --target bolt llvm-objdump check-bolt > /build/latest-upstream-tests.log 2>&1 || \
    { tail -n 100 /build/latest-upstream-tests.log; exit 1; }
RUN --mount=type=cache,id=bolt-7f77fa-amd64-build,target=/build,sharing=locked \
    cmake --build /build --parallel "$RELEASE_JOBS" --target install-llvm-bolt install-merge-fdata install-bolt_rt && \
    cp /build/latest-upstream-tests.log /opt/bolt/upstream-tests.log && \
    cp /current.lock.json /opt/bolt/baseline.lock.json && \
    { cmake --version; clang --version; ld.lld --version; gcc --version; } > /opt/bolt/build-tools.txt && \
    cp -a /opt/bolt /opt/bolt-upstream



FROM latestbase AS patched
COPY patches /patches
RUN git -C /src apply --check /patches/hot-leaf-packing.patch && \
    git -C /src apply /patches/hot-leaf-packing.patch
RUN --mount=type=cache,id=bolt-7f77fa-amd64-build,target=/build,sharing=locked \
    cmake --build /build --parallel "$RELEASE_JOBS" --target bolt check-bolt PassTests > /build/patched-tests.log 2>&1 || \
    { tail -n 150 /build/patched-tests.log; exit 1; }
RUN --mount=type=cache,id=bolt-7f77fa-amd64-build,target=/build,sharing=locked \
    /build/tools/bolt/unittests/Passes/PassTests --gtest_filter='HotLeafPacking.*' > /build/hot-leaf-unit-tests.log && \
    cp /build/hot-leaf-unit-tests.log /opt/bolt/hot-leaf-unit-tests.log
RUN --mount=type=cache,id=bolt-7f77fa-amd64-build,target=/build,sharing=locked \
    cmake --build /build --parallel "$RELEASE_JOBS" --target install-llvm-bolt install-merge-fdata install-bolt_rt && \
    cp /build/patched-tests.log /opt/bolt/patched-tests.log
FROM ubuntu:24.04 AS runtime
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git python3 build-essential binutils libzstd1 zlib1g \
    libxml2 libedit2 && rm -rf /var/lib/apt/lists/*
COPY --from=patched /opt/bolt/bin/llvm-bolt /opt/bolt/bin/llvm-bolt
COPY --from=patched /opt/bolt/bin/merge-fdata /opt/bolt/bin/merge-fdata
COPY --from=patched /opt/bolt/lib /opt/bolt/lib
COPY --from=patched /opt/bolt/patched-tests.log /opt/bolt/patched-tests.log
COPY --from=patched /opt/bolt/hot-leaf-unit-tests.log /opt/bolt/hot-leaf-unit-tests.log
COPY --from=patched /opt/bolt-upstream/bin/llvm-bolt /opt/bolt-upstream/bin/llvm-bolt
COPY --from=patched /opt/bolt-upstream/lib /opt/bolt-upstream/lib
COPY --from=patched /opt/bolt-upstream/upstream-tests.log /opt/bolt-upstream/upstream-tests.log
COPY --from=patched /opt/bolt-upstream/build-tools.txt /opt/bolt-upstream/build-tools.txt
ENV PATH="/opt/bolt/bin:${PATH}"
LABEL org.opencontainers.image.title="BOLT hot leaf packing research prototype" \
      org.opencontainers.image.version="2026-12-12" \
      org.opencontainers.image.revision="7f77fa55566f0b105a5c37e9356fb3bd99523dbd" \
      io.bolt-lab.scope="hot-leaf-packing-prototype" \
      io.bolt-lab.ai-assisted="true"
WORKDIR /project
COPY current.lock.json /project/baseline.lock.json
COPY reproduce_full.py run_experiment.py Dockerfile LICENSE-LLVM.txt /project/
COPY tools /project/tools
COPY tests /project/tests
COPY workloads /project/workloads
COPY patches /project/patches

RUN mkdir -p prebuilt && \
 gcc -O2 -g -std=c11 -march=x86-64 -mtune=generic -fno-pie -no-pie -fno-omit-frame-pointer -fno-reorder-blocks-and-partition -Wl,--emit-relocs -Wl,--build-id=sha1 workloads/dispatch.c -o prebuilt/dispatch && \
 gcc -O2 -g -std=c11 -march=x86-64 -mtune=generic -fno-pie -no-pie -fno-omit-frame-pointer -fno-reorder-blocks-and-partition -Wl,--emit-relocs -Wl,--build-id=sha1 workloads/stream.c -o prebuilt/stream && \
 python3 -c 'import json; from pathlib import Path; c=json.load(open("workloads/cases.json")); [(v.pop("source"),v.update(binary="/project/prebuilt/"+k)) for k,v in c.items()]; Path("workloads/prebuilt-cases.json").write_text(json.dumps(c,indent=2)+"\n")' && \
 python3 tools/prepare_leaf_workloads.py
RUN --mount=type=secret,id=github_ca,required=true \
 GIT_SSL_CAINFO=/run/secrets/github_ca python3 tools/prepare_zstd.py --out /project/build/zstd --jobs 1

ENTRYPOINT ["python3","/project/reproduce_full.py"]