module.exports = {
  apps: [
    {
      name: "monitori",
      script: "server.py",
      interpreter: "python3",
      cwd: __dirname,
      exec_mode: "fork",
      instances: 1,
      watch: ["server.py"],
      ignore_watch: ["data"],
    },
  ],
};
