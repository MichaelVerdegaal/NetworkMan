// Shared by the server-rendered tables and the client scripts that show details.

const timestampFormatter = new Intl.DateTimeFormat("sv-SE", {
	year: "numeric",
	month: "2-digit",
	day: "2-digit",
	hour: "2-digit",
	minute: "2-digit",
	second: "2-digit",
	hourCycle: "h23",
});

const BYTE_UNITS = ["B", "kB", "MB", "GB", "TB"];

export function formatTimestamp(value: string): string {
	return timestampFormatter.format(new Date(value));
}

export function formatBytes(bytes: number): string {
	// One decimal below 10, so "9.5 kB" but "95 kB".
	const fractionDigits = (value: number): number => (value < 9.95 ? 1 : 0);
	let value = bytes;
	let unit = 0;
	// Compare the rounded value, so 999,999 B becomes "1.0 MB" and not "1000 kB".
	while (
		unit < BYTE_UNITS.length - 1 &&
		Number(value.toFixed(fractionDigits(value))) >= 1000
	) {
		value /= 1000;
		unit += 1;
	}
	if (unit === 0) return `${value} B`;
	return `${value.toFixed(fractionDigits(value))} ${BYTE_UNITS[unit]}`;
}

export function formatDuration(milliseconds: number): string {
	if (milliseconds < 1000) return `${milliseconds} ms`;
	const tenthsOfSeconds = Math.round(milliseconds / 100);
	if (tenthsOfSeconds < 600) return `${(tenthsOfSeconds / 10).toFixed(1)} s`;
	const totalSeconds = Math.round(milliseconds / 1000);
	const totalMinutes = Math.floor(totalSeconds / 60);
	if (totalMinutes < 60) return `${totalMinutes} min ${totalSeconds % 60} s`;
	return `${Math.floor(totalMinutes / 60)} h ${totalMinutes % 60} min`;
}

// "Category", "Category: Web" or "Category: Web +2".
export function formatSelection(label: string, selectedLabels: string[]): string {
	const [first, ...rest] = selectedLabels;
	if (first === undefined) return label;
	return rest.length === 0 ? `${label}: ${first}` : `${label}: ${first} +${rest.length}`;
}
