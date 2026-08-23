// The date range form sends calendar days in the server's time zone, the same zone
// the pages display timestamps in. The API wants an inclusive start and an exclusive
// end in UTC. A date-time string without an offset parses as local time.
export function dateRangeQuery(searchParams: URLSearchParams): Record<string, string> {
	const query: Record<string, string> = {};
	const start = new Date(`${searchParams.get("start")}T00:00:00`);
	const end = new Date(`${searchParams.get("end")}T00:00:00`);
	if (!Number.isNaN(start.getTime())) query.start = start.toISOString();
	if (!Number.isNaN(end.getTime())) {
		end.setDate(end.getDate() + 1);
		query.end = end.toISOString();
	}
	return query;
}
