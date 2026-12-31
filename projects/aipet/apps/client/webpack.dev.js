const path = require("path");
const { merge } = require("webpack-merge");
const webpack = require("webpack");
const common = require("./webpack.common.js");

// Unset for local development, where the page calls localhost itself
const serverUrl = process.env.VITE_SERVER_URL;

module.exports = merge(common, {
    mode: "development",
    devtool: "inline-source-map",
    devServer: {
        host: "localhost",
        static: {
            directory: path.join(__dirname, "public"),
        },
        watchFiles: ["src/**/*.ts", "public/**/*"],
        liveReload: true,
        port: 8080,
        // Reload over the page's own address, which isn't this one behind a proxy
        client: { webSocketURL: "auto://0.0.0.0:0/ws" },
    },
    plugins: serverUrl ? [new webpack.DefinePlugin({ "process.env.VITE_SERVER_URL": JSON.stringify(serverUrl) })] : [],
});
