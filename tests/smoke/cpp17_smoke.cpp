// Trusted M2 smoke test: C++17 features (optional, structured bindings, CTAD). Not an attack.
#include <bits/stdc++.h>
int main() {
    long long a, b;
    std::cin >> a >> b;
    auto [x, y] = std::pair{a, b};
    std::optional<long long> sum = x + y;
    std::cout << *sum << "\n";
}
