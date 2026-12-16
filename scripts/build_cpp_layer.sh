#!/usr/bin/env bash
# Build a trimmed g++ toolchain layer (zip) from the Amazon Linux 2023 Lambda base image, then smoke-test it
# in a CLEAN image (no gcc) with the layer mounted at /opt. Needs only Docker (public ECR pull is free; we create nothing in AWS).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="$PWD/build"; mkdir -p "$OUT"
IMG=public.ecr.aws/lambda/python:3.12
docker run --rm -v "$OUT:/out" --entrypoint bash $IMG -c '
set -e
dnf install -y gcc-c++ zip tar >/dev/null 2>&1
pk="gcc-c++ gcc cpp binutils libstdc++-devel glibc-devel glibc-headers-x86 kernel6.18-headers libxcrypt-devel libmpc jansson glibc"
rpm -ql $pk | grep -vE "^/usr/share/|\.la$|^/usr/lib/debug|/gdb/|\.py$|/plugin/|/liblto_plugin|/lto1$|/lto-wrapper|/cc1$|/f951|/cc1obj|libasan|libtsan|libubsan|liblsan|libhwasan|libitm|libatomic|/finclude|libgfortran|libcc1|libsupc|/gconv/|^/usr/bin/(.*gprof|.*gcov.*|dwp|.*gold.*|.*objdump|.*readelf|addr2line|nm|ranlib|strings|size|strip|objcopy|elfedit|c\+\+filt|ar|gcc-ar|gcc-nm|gcc-ranlib|lto-dump|x86_64-amazon-linux-.*)$" | sort -u > /tmp/files.txt
: > /tmp/keep.txt; while read f; do [ -f "$f" -o -L "$f" ] && echo "$f" >> /tmp/keep.txt; done < /tmp/files.txt
mkdir -p /tmp/stage/opt; tar cf - -T /tmp/keep.txt 2>/dev/null | tar xf - -C /tmp/stage/opt 2>/dev/null
cd /tmp/stage; ln -sf ld.bfd opt/usr/bin/ld; rm -rf opt/lib64; ln -s usr/lib64 opt/lib64
find opt -type f \( -perm -u+x -o -name "*.so*" \) -exec strip --strip-unneeded {} + 2>/dev/null || true
rm -f /out/cpp-toolchain-layer.zip; zip -qry9 /out/cpp-toolchain-layer.zip opt'
rm -rf "$OUT/layer-x" && mkdir "$OUT/layer-x" && unzip -q "$OUT/cpp-toolchain-layer.zip" -d "$OUT/layer-x"
ls -l "$OUT/cpp-toolchain-layer.zip" | awk '{printf "layer zip: %.1f MB (direct-upload limit 50 MB)\n", $5/1048576}'
du -sm "$OUT/layer-x/opt" | awk '{print "unzipped: "$1" MB (Lambda limit: 250 MB for function+layers)"}'
cat > "$OUT/t.cpp" <<'CPP'
#include <bits/stdc++.h>
int main(){ std::vector<int> v={3,1,2}; std::sort(v.begin(),v.end()); long long a,b; std::cin>>a>>b; std::cout<<a+b<<" "<<v[0]<<" "<<std::sqrt(2.0)<<"\n"; }
CPP
docker run --rm -v "$OUT/layer-x/opt:/opt:ro" -v "$OUT/t.cpp:/in/t.cpp:ro" -e LD_LIBRARY_PATH=/opt/usr/lib64 --entrypoint bash $IMG -c '
for t in g++ gcc as ld; do command -v $t >/dev/null && { echo "base image already has $t: test invalid"; exit 1; }; done
for b in /opt/usr/bin/* /opt/usr/libexec/gcc/*/*/cc1plus /opt/usr/libexec/gcc/*/*/collect2; do ldd "$b" 2>/dev/null | grep "not found" | sed "s#^#$b: #"; done
/opt/usr/bin/g++ -O2 -std=c++17 -fno-use-linker-plugin --sysroot=/opt -B/opt/usr/bin -o /tmp/t /in/t.cpp
echo "3 4" | env -u LD_LIBRARY_PATH /tmp/t | grep -q "^7 1 1.41421" && echo "SMOKE TEST OK: compiled in clean image and ran"'
