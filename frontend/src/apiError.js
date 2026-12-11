function detailMessage(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => {
      const field = Array.isArray(item?.loc)
        ? item.loc.filter((part) => part !== "body").join(".")
        : "";
      return `${field ? `${field}: ` : ""}${item?.msg || "Invalid value"}`;
    }).join("; ");
  }
  if (detail && typeof detail === "object") {
    return JSON.stringify(detail);
  }
  return "";
}

export async function getApiError(response, fallback = "Request failed") {
  let data = null;
  try {
    data = await response.json();
  } catch {
    return `${fallback} (${response.status})`;
  }

  const detail = detailMessage(data?.detail);
  if (detail) return `${detail} (HTTP ${response.status})`;
  return `${fallback} (${response.status})`;
}

export async function throwApiError(response, fallback) {
  throw new Error(await getApiError(response, fallback));
}
