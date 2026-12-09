document.addEventListener("DOMContentLoaded", function () {
  // Mobile dashboard sidebar toggle
  const toggleBtn = document.getElementById("sidebarToggle");
  const sidebar = document.getElementById("dashboardSidebar");
  const backdrop = document.getElementById("sidebarBackdrop");

  if (toggleBtn && sidebar) {
    toggleBtn.addEventListener("click", function () {
      sidebar.classList.toggle("show");
      if (backdrop) backdrop.classList.toggle("d-none");
    });
  }
  if (backdrop && sidebar) {
    backdrop.addEventListener("click", function () {
      sidebar.classList.remove("show");
      backdrop.classList.add("d-none");
    });
  }

  // Toggle custom date range fields in admin fee filters
  const presetSelect = document.getElementById("datePresetSelect");
  const customRangeBoxes = document.querySelectorAll(".custom-date-range");
  if (presetSelect && customRangeBoxes.length > 0) {
    const syncDates = () => {
      const show = presetSelect.value === "custom";
      customRangeBoxes.forEach((el) => el.classList.toggle("d-none", !show));
    };
    presetSelect.addEventListener("change", syncDates);
    syncDates();
  }

  // Auto-fill base fee when selecting a route & plan in Assign Fee modal
  const feeRouteSelect = document.getElementById("assignFeeRoute");
  const feePlanSelect = document.getElementById("assignFeePlan");
  const feeBaseInput = document.getElementById("assignFeeBase");
  if (feeRouteSelect && feePlanSelect && feeBaseInput) {
    const autofillFee = () => {
      const selected = feeRouteSelect.options[feeRouteSelect.selectedIndex];
      if (!selected || !selected.value) return;
      const monthly = selected.getAttribute("data-monthly");
      const semester = selected.getAttribute("data-semester");
      feeBaseInput.value = feePlanSelect.value === "Semester" ? semester : monthly;
    };
    feeRouteSelect.addEventListener("change", autofillFee);
    feePlanSelect.addEventListener("change", autofillFee);
  }

  // Toggle targeted student list in admin notifications
  const audienceSelect = document.getElementById("targetAudienceSelect");
  const studentChecklist = document.getElementById("selectedStudentsBox");
  if (audienceSelect && studentChecklist) {
    const syncAudience = () => {
      studentChecklist.classList.toggle("d-none", audienceSelect.value !== "Selected");
    };
    audienceSelect.addEventListener("change", syncAudience);
    syncAudience();
  }
});
