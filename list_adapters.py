import ifaddr

adapters = ifaddr.get_adapters(include_unconfigured=False)

for adapter in adapters:
    print(f"\nIPs of network adapter '{adapter.nice_name}'")
    if adapter.ips:
        for ip in adapter.ips:
            print(f"\t{ip.ip} {ip.network_prefix}")
    else:
        print("\tNo IPs configured")
