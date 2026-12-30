const form = document.querySelector("#login-form");
const errorMessage = document.querySelector("#login-error");
const submitButton = document.querySelector("#login-button");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorMessage.textContent = "";
  submitButton.disabled = true;
  const fields = new FormData(form);
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: fields.get("username"),
        password: fields.get("password"),
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Login gagal.");
    window.location.replace("/");
  } catch (error) {
    errorMessage.textContent = error.message;
    submitButton.disabled = false;
  }
});
