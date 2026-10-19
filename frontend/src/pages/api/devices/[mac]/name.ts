import type { APIRoute } from "astro";
import { BACKEND_URL } from "../../../../backend";

export const prerender = false;

export const PATCH: APIRoute = async ({ params, request }) => {
	// The MAC stays percent-encoded, as the browser sent it.
	const upstream = await fetch(`${BACKEND_URL}/devices/${params.mac}/name`, {
		method: "PATCH",
		headers: { "Content-Type": "application/json" },
		body: await request.text(),
	});

	return new Response(upstream.body, {
		status: upstream.status,
		headers: {
			"Content-Type": upstream.headers.get("Content-Type") ?? "application/json",
		},
	});
};
