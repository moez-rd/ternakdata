import { h } from "vue";
import DefaultTheme, { VPBadge } from "vitepress/theme";
import "./custom.css";

export default {
  extends: DefaultTheme,
  Layout() {
    return h(DefaultTheme.Layout, null, {
      "nav-bar-title-after": () =>
        h(VPBadge, { type: "warning", text: "unstable", class: "nav-unstable-badge" }),
    });
  },
};
