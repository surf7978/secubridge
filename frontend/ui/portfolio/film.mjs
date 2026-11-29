const player = document.getElementById("secubridge-film");

document.querySelectorAll("[data-film-start]").forEach(button => {
    button.addEventListener("click", () => {
        player.currentTime = Number(button.dataset.filmStart);
        player.play().catch(() => {});
    });
});
