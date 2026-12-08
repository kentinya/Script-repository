#include "AppSwcTMS_MemMap.h"
void AppSwcTMS_Step(void)
{
  /* DataTypeConversion: '<S2>/Data_Conversion_5989'
   * Inport: '<Root>/ZCUL_SystemPowerSource_Value'
   */
  (void)Rte_Read_ZCUL_SystemPowerSource_Value
    (&SIN_VeICCAN_ZCUL_SystemPowerSource);

  /* DataTypeConversion: '<S2>/Data_Conversion_5583'
   * Inport: '<Root>/ZCUL_SystemPowerModeValid_Value'
   */
  (void)Rte_Read_ZCUL_SystemPowerModeValid_Value
    (&SIN_VeICCAN_ZCUL_SystemPowerModeValid);

}
