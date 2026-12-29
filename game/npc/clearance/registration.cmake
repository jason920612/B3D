file(SHA256 "${POLICY_LIB}" binary_sha)
file(SHA256 "${CMAKE_CURRENT_LIST_DIR}/../steer_policy.h" api_sha)
file(SHA256 "${CMAKE_CURRENT_LIST_DIR}/clearance.cpp" source_sha)
string(SHA256 digest "clearance.v1:${api_sha}:${source_sha}:${PLATFORM}")
file(WRITE "${HEADER}.tmp"
    "#pragma once\n#define B3D_CLEARANCE_DIGEST \"${digest}\"\n"
    "#define B3D_CLEARANCE_BINARY \"${binary_sha}\"\n")
file(RENAME "${HEADER}.tmp" "${HEADER}")
