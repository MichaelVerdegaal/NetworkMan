INSERT INTO flows (
    src_ip,
    src_port,
    src_mac,
    dst_ip,
    dst_port,
    dst_mac,
    protocol,
    bidirectional_first_seen,
    bidirectional_last_seen
) VALUES (
    :src_ip,
    :src_port,
    :src_mac,
    :dst_ip,
    :dst_port,
    :dst_mac,
    :protocol,
    :bidirectional_first_seen,
    :bidirectional_last_seen
);
