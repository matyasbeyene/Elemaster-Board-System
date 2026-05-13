// static/js/timeout.js
window.onload = function () {
    setTimeout(function () {
        alert("Timeout error");
        window.location.href = "/logging_board_id";
    }, 300000); // 30,000 milliseconds = 30 seconds
};
