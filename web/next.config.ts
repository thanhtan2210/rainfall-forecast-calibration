import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const withNextIntl = createNextIntlPlugin("./i18n/request.ts");

const nextConfig: NextConfig = {
  output: "standalone", // image Docker gọn (ops/docker/Dockerfile.web)
  poweredByHeader: false,
  serverExternalPackages: ["pg"],
};

export default withNextIntl(nextConfig);
