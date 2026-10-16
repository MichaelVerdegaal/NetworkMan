import type { APIRoute } from "astro";

export const prerender = false;

export const GET: APIRoute = async ({ url }) => {
	const mac = url.searchParams.get("mac");
	if (!mac) {
		return Response.json({ detail: "mac is required" }, { status: 400 });
	}

	const apiUrl = new URL("/flows", "http://127.0.0.1:8000");
	apiUrl.searchParams.set("mac", mac);

	try {
		const response = await fetch(apiUrl);
		return new Response(response.body, {
			status: response.status,
			headers: {
				"content-type": response.headers.get("content-type") ?? "application/json",
			},
		});
	} catch (error) {
		console.error("Unable to load flows for the device Drawer", error);
		return Response.json({ detail: "Flow API unavailable" }, { status: 502 });
	}
};
