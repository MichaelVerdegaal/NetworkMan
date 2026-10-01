CREATE TABLE flows (
	src_ip TEXT,
	src_port INTEGER,
	src_mac TEXT,
	dst_ip TEXT,
	dst_port INTEGER,
	dst_mac TEXT,
	protocol TEXT,
	bidirectional_first_seen TEXT,
	bidirectional_last_seen TEXT,
	PRIMARY KEY (
		bidirectional_first_seen,
		bidirectional_last_seen,
		src_ip,
		src_port,
		dst_ip,
		dst_port
	)
)
CREATE TABLE flows (
	src_ip TEXT,
	src_port INTEGER,
	src_mac TEXT,
	dst_ip TEXT,
	dst_port INTEGER,
	dst_mac TEXT,
	protocol TEXT,
	bidirectional_first_seen TEXT,
	bidirectional_last_seen TEXT,
	PRIMARY KEY (
		bidirectional_first_seen,
		bidirectional_last_seen,
		src_ip,
		src_port,
		dst_ip,
		dst_port
	)
)
