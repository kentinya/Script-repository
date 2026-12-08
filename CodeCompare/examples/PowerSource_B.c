#include "AppSwcTMS_MemMap.h"
void AppSwcTMS_Step(void)
{
  (void)Rte_Read_ZCUL_Fwiper_washing_Sts_Value
    (&SIN_VeICCAN_ZCUL_Fwiper_washing_Sts);

  /* DataTypeConversion: '<S2>/DTC_In_0164'
   * Inport: '<Root>/ZCUL_SystemPowerSource_Value'
   */
  (void)Rte_Read_ZCUL_SystemPowerSource_Value
    (&SIN_VeICCAN_ZCUL_SystemPowerSource);

  /* DataTypeConversion: '<S2>/DTC_In_0163'
   * Inport: '<Root>/ZCUL_SystemPowerModeValid_Value'
   */
  (void)Rte_Read_ZCUL_SystemPowerModeValid_Value
    (&SIN_VeICCAN_ZCUL_SystemPowerModeValid);

}
