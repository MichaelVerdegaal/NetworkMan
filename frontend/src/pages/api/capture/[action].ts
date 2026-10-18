import type { APIRoute } from "astro";
import { BACKEND_URL } from "../../../backend";

export const prerender = false;

export const POST: APIRoute = async ({ params, request }) => {
	const action = params.action;
	if (action !== "start" && action !== "stop") {
		return new Response(null, { status: 404 });
	}

	const contentType = request.headers.get("Content-Type");
	const headers = contentType ? { "Content-Type": contentType } : undefined;
	const body = await request.text();
	const upstream = await fetch(`${BACKEND_URL}/capture/${action}`, {
		method: "POST",
		headers,
		body: body || undefined,
	});

	return new Response(upstream.body, {
		status: upstream.status,
		headers: {
			"Content-Type": upstream.headers.get("Content-Type") ?? "application/json",
		},
	});
};
