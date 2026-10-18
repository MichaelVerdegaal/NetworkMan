import type { APIRoute } from "astro";
import { BACKEND_URL } from "../../../backend";

export const prerender = false;

export const GET: APIRoute = async ({ request }) => {
	const requestUrl = new URL(request.url);
	const lastEventId =
		request.headers.get("Last-Event-ID") || requestUrl.searchParams.get("lastEventId");
	const headers = lastEventId ? { "Last-Event-ID": lastEventId } : undefined;
	const upstream = await fetch(`${BACKEND_URL}/capture/events`, {
		signal: request.signal,
		headers,
	});

	return new Response(upstream.body, {
		headers: {
			"Content-Type": "text/event-stream",
			"Cache-Control": "no-cache",
		},
	});
};
